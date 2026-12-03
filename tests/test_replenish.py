import csv
import json
import math
import random

from replenish import theory as th
from replenish.agent import analyze, monte_carlo
from replenish.cli import main
from replenish.evaluate import run
from replenish.io import DataError, load_current, load_params
from replenish.sim import TrueSku, demand_series, lead_times, poisson, simulate


def P(sku="A", d=10, sd=3, L=4, sdL=1, cost=10.0, margin=5.0):
    return th.SkuParams(sku, d, sd, L, sdL, cost, margin)


# ---- theory (numbers verified by hand) ---------------------------------------------------------
def test_standard_formulas():
    assert abs(th.loss_function(0) - 0.3989) < 1e-3 and th.loss_function(3) < 0.001
    assert abs(th.z_for_service(0.95) - 1.6449) < 1e-3 and th.z_for_service(0.5) == 0
    assert abs(th.ltd_sigma(10, 3, 4, 1) - math.sqrt(136)) < 1e-9                       # 4*9 + 100*1
    assert th.eoq(1000, 50, 10, 0.25) == 200.0                                          # sqrt(2*1000*50/2.5)
    for bad in (0.4, 1.0):
        try:
            th.z_for_service(bad)
        except ValueError:
            continue
        raise AssertionError(bad)


def test_lead_time_variability_raises_safety_stock():
    assert th.ltd_sigma(10, 3, 4, 2) > th.ltd_sigma(10, 3, 4, 0) == math.sqrt(4 * 9)
    assert th.policy_for_z(P(sdL=2), 1.65)["safety_stock"] > th.policy_for_z(P(sdL=0), 1.65)["safety_stock"]


def test_policy_structure():
    pol = th.policy_for_z(P(), 1.645)
    assert pol["reorder_point"] == round(10 * 4 + pol["safety_stock"], 1) and pol["order_up_to"] == round(pol["reorder_point"] + pol["Q"], 1)


def test_fill_rate_increases_with_z_and_is_bounded():
    p = P()
    rates = [th.expected_fill_rate(p, z) for z in (0, 1, 2, 3)]
    assert rates == sorted(rates) and all(0 <= r <= 1 for r in rates)


# ---- budget allocation --------------------------------------------------------------------------------
def test_allocation_respects_budget_and_is_monotonic():
    skus = [P("A"), P("B", d=30, cost=4, margin=9), P("C", d=3, cost=50, margin=2)]
    assert set(th.allocate_safety_stock(skus, 0).values()) == {0.0}
    small, big = th.allocate_safety_stock(skus, 200), th.allocate_safety_stock(skus, 2000)
    assert th.investment(skus, small) <= 200 and th.investment(skus, big) <= 2000
    assert sum(big.values()) > sum(small.values()) and all(v <= 3.5 for v in big.values())


def test_allocation_prefers_cheap_high_margin_skus_and_beats_equal_split():
    cheap_valuable = P("good", d=20, sd=6, cost=2, margin=20)
    dear_cheap_margin = P("poor", d=20, sd=6, cost=80, margin=1)
    skus = [cheap_valuable, dear_cheap_margin]
    z = th.allocate_safety_stock(skus, 300)
    assert z["good"] > z["poor"]

    def shortage_value(zz):
        return sum(p.sigma_ltd * th.loss_function(zz[p.sku]) * (p.d * 365 / p.Q) * p.margin for p in skus)

    equal_z = 300 / sum(p.unit_cost * p.sigma_ltd for p in skus)             # same budget, one z for everyone
    assert shortage_value(z) < shortage_value({p.sku: equal_z for p in skus})


def test_zero_variance_sku_gets_nothing():
    assert th.allocate_safety_stock([th.SkuParams("Z", 10, 0, 4, 0, 5.0, 5.0)], 1000) == {"Z": 0.0}


# ---- simulation ------------------------------------------------------------------------------------------
TRUE = TrueSku("T", base=20, cv=0.3, L=5, sd_L=1, unit_cost=10, margin=4)


def test_simulation_is_deterministic_and_nonnegative():
    mk = lambda: (demand_series(TRUE, 60, random.Random(1)), lead_times(TRUE, 20, random.Random(2)))
    d1, l1 = mk(); d2, l2 = mk()
    assert d1 == d2 and l1 == l2 and min(d1) >= 0 and min(l1) >= 1
    assert simulate(d1, l1, 150, 400, TRUE) == simulate(d2, l2, 150, 400, TRUE)


def test_extreme_policies_behave_as_expected():
    d, l = demand_series(TRUE, 90, random.Random(3)), lead_times(TRUE, 30, random.Random(4))
    rich = simulate(d, l, 5000, 9000, TRUE)
    poor = simulate(d, l, 0, 1, TRUE)
    assert rich["fill_rate"] == 1.0 and rich["lost_margin"] == 0 and poor["fill_rate"] < rich["fill_rate"]
    assert rich["holding_cost"] > poor["holding_cost"]


def test_poisson_mean_is_right():
    rng = random.Random(5)
    for lam in (3.0, 80.0):
        xs = [poisson(rng, lam) for _ in range(4000)]
        assert abs(sum(xs) / len(xs) - lam) < 0.1 * lam


# ---- agent ---------------------------------------------------------------------------------------------------
def test_analyze_without_budget_targets_service_level_for_every_sku():
    recs, props = analyze([P("A"), P("B", d=40)], alpha=0.95)
    assert all(abs(r.policy["z"] - 1.645) < 0.01 for r in recs) and props == []


def test_proposals_are_gated_by_working_capital_and_service_impact():
    p = P("A", d=10, sd=3, L=4, sdL=1)
    pol = th.policy_for_z(p, th.z_for_service(0.95))
    same = {"A": {"reorder_point": pol["reorder_point"] * 1.05, "order_up_to": 100}}
    assert analyze([p], same, 0.95)[1] == []                                          # change under 10%: no proposal
    big_increase = {"A": {"reorder_point": 1.0, "order_up_to": 100}}                  # recommending a large rise
    props = analyze([p], big_increase, 0.95)[1]
    assert props and props[0].requires_approval and props[0].risk == "medium" and props[0].status == "proposed"
    tiny_cheap = th.SkuParams("B", 1, 0.5, 2, 0.1, 0.5, 1.0)
    pol_b = th.policy_for_z(tiny_cheap, 1.645)
    small_up = {"B": {"reorder_point": pol_b["reorder_point"] * 0.9, "order_up_to": 50}}
    pr = analyze([tiny_cheap], small_up, 0.95)[1]
    assert pr and pr[0].risk == "low" and not pr[0].requires_approval                # cheap, small change: no approval needed


def test_monte_carlo_and_notes():
    p = P("A", L=4, sdL=3)
    recs, _ = analyze([p], {"A": {"reorder_point": 30, "order_up_to": 60}}, 0.95, mc_reps=5)
    assert recs[0].mc_current and recs[0].mc_recommended and any("lead time is highly variable" in n for n in recs[0].notes)
    assert monte_carlo(p, 100, 200, 5)["fill_rate_mean"] >= monte_carlo(p, 5, 10, 5)["fill_rate_mean"]


# ---- io -----------------------------------------------------------------------------------------------------------
def _csv(path, header, rows):
    with open(path, "w", newline="") as f:
        w = csv.writer(f); w.writerow(header); w.writerows(rows)


def test_load_params_zero_fills_and_reports_bad_rows(tmp_path):
    rows = [[f"2026-01-{d:02d}", "A", 10] for d in range(1, 11)] + [["bad-date", "A", 5], ["2026-01-03", "A", -2]]
    _csv(tmp_path / "s.csv", ["date", "sku", "units"], rows)
    _csv(tmp_path / "c.csv", ["sku", "lead_time_days", "lead_time_sd_days", "unit_cost", "margin_per_unit"], [["A", 5, 1, 10, 4], ["B", 5, 1, 10, 4], ["C", -1, 0, 1, 1]])
    skus, notes = load_params(tmp_path / "s.csv", tmp_path / "c.csv", window_days=20)
    assert [p.sku for p in skus] == ["A"] and abs(skus[0].d - 5.0) < 1e-9          # 10 days of 10 units + 10 zero days over a 20-day window
    text = " ".join(notes)
    assert "skipped" in text and "B: in catalog but has no sales history" in text and "non-positive" in text


def test_missing_files_and_columns_are_clear_errors(tmp_path):
    _csv(tmp_path / "s.csv", ["date", "sku"], [])
    for fn, args in ((load_params, (tmp_path / "s.csv", tmp_path / "c.csv")), (load_current, (tmp_path / "nope.csv",))):
        try:
            fn(*args)
        except DataError as e:
            assert "missing" in str(e)
            continue
        raise AssertionError


# ---- evaluation floors on held-out seeds -------------------------------------------------------------------------------
def test_agent_beats_cover_rule_on_cost_at_equal_safety_stock_money():
    r = run([301, 302, 303], n_skus=20, reps=4)["policies"]
    cover, iso, full = (r["cover rule (lead time + 3 days)"], r["agent safety stock, cover-rule order qty (isolates allocation)"],
                        r["agent (full variance + budget allocation)"])
    assert iso["cost_per_sku_90d"] < cover["cost_per_sku_90d"]                       # allocation alone helps
    assert iso["margin_weighted_fill_rate"] >= cover["margin_weighted_fill_rate"] - 0.003
    assert full["cost_per_sku_90d"] < cover["cost_per_sku_90d"] and full["avg_inventory_value_per_sku"] < cover["avg_inventory_value_per_sku"]
    assert r["textbook (ignores lead-time variability)"]["margin_weighted_fill_rate"] < full["margin_weighted_fill_rate"]


# ---- cli -------------------------------------------------------------------------------------------------------------
def test_cli_demo_and_approval_flow(tmp_path):
    assert main(["demo", "--out", str(tmp_path)]) == 0
    for f in ("report.md", "proposals.json", "recommendations.csv", "data/sales.csv"):
        assert (tmp_path / f).exists(), f
    props = json.loads((tmp_path / "proposals.json").read_text())
    assert props and all(p["status"] == "proposed" for p in props)
    pid = props[0]["id"]
    assert main(["approve", pid, "--out", str(tmp_path), "--by", "planner"]) == 0
    assert main(["approve", pid, "--out", str(tmp_path)]) == 1                       # cannot decide twice
    assert main(["reject", "P-999", "--out", str(tmp_path)]) == 1


def test_cli_recommend_on_bad_data_returns_error_code(tmp_path):
    (tmp_path / "s.csv").write_text("date,sku\n"); (tmp_path / "c.csv").write_text("sku\n")
    assert main(["recommend", "--sales", str(tmp_path / "s.csv"), "--catalog", str(tmp_path / "c.csv"), "--out", str(tmp_path / "o")]) == 2
