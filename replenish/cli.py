"""python -m replenish.cli demo | recommend | evaluate | approve"""
from __future__ import annotations

import argparse
import csv
import json
import random
from dataclasses import asdict
from pathlib import Path

from . import theory as th
from .agent import analyze
from .evaluate import make_catalog, run
from .io import DataError, load_current, load_params
from .report import to_markdown
from .sim import demand_series, estimate, lead_times


def _write(out: Path, recs, props, budget, alpha, notes):
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.md").write_text(to_markdown(recs, props, budget, alpha, notes))
    (out / "proposals.json").write_text(json.dumps([asdict(p) for p in props], indent=2))
    with (out / "recommendations.csv").open("w", newline="") as f:
        w = csv.writer(f); w.writerow(["sku", "reorder_point", "order_up_to", "safety_stock", "est_fill_rate"])
        for r in recs:
            w.writerow([r.sku, r.policy["reorder_point"], r.policy["order_up_to"], r.policy["safety_stock"], r.fill_rate_est])


def _demo_data(seed: int, out: Path):
    cat = make_catalog(seed, 30)
    est = []
    sales, catalog, current = [], [], []
    from datetime import date, timedelta
    for t in cat:
        rng = random.Random(f"hist-{seed}-{t.sku}")
        hist = demand_series(t, 180, rng)
        lts = lead_times(t, 12, rng)
        est.append(estimate(t, hist, lts))
        for i, u in enumerate(hist):
            sales.append([(date(2026, 1, 1) + timedelta(days=i)).isoformat(), t.sku, u])
        p = est[-1]
        catalog.append([t.sku, round(p.L, 2), round(p.sd_L, 2), t.unit_cost, t.margin])
        s = (p.L + 3) * p.d
        current.append([t.sku, round(s, 1), round(s + 14 * p.d, 1)])
    out.mkdir(parents=True, exist_ok=True)
    for name, hdr, rows in (("sales.csv", ["date", "sku", "units"], sales), ("catalog.csv", ["sku", "lead_time_days", "lead_time_sd_days", "unit_cost", "margin_per_unit"], catalog),
                            ("current.csv", ["sku", "reorder_point", "order_up_to"], current)):
        with (out / name).open("w", newline="") as f:
            w = csv.writer(f); w.writerow(hdr); w.writerows(rows)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="replenish")
    sub = p.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("demo"); d.add_argument("--out", default="out"); d.add_argument("--seed", type=int, default=7)
    r = sub.add_parser("recommend"); r.add_argument("--sales", required=True); r.add_argument("--catalog", required=True)
    r.add_argument("--current"); r.add_argument("--budget", type=float); r.add_argument("--service", type=float, default=0.95); r.add_argument("--mc", type=int, default=30); r.add_argument("--out", default="out")
    e = sub.add_parser("evaluate"); e.add_argument("--seeds", type=int, default=8); e.add_argument("--seed-start", type=int, default=101)
    for name in ("approve", "reject"):
        a = sub.add_parser(name); a.add_argument("proposal_id"); a.add_argument("--out", default="out"); a.add_argument("--by", default="human")
    a = p.parse_args(argv)
    try:
        if a.cmd == "demo":
            out = Path(a.out); _demo_data(a.seed, out / "data")
            return _recommend(out / "data", out, None, 0.95, 30, auto_budget=True)
        if a.cmd == "recommend":
            return _recommend(None, Path(a.out), a, a.service, a.mc)
        if a.cmd == "evaluate":
            res = run(list(range(a.seed_start, a.seed_start + a.seeds)), reps=6)
            base = res["policies"]["cover rule (lead time + 3 days)"]
            print(f"{'policy':64} {'fill':>6} {'cost/SKU':>9} {'inventory':>10}  vs cover rule")
            for k, v in res["policies"].items():
                print(f"{k:64} {v['margin_weighted_fill_rate']:.3f} {v['cost_per_sku_90d']:>9} {v['avg_inventory_value_per_sku']:>10}  "
                      f"cost {v['cost_per_sku_90d'] / base['cost_per_sku_90d'] - 1:+.0%}, inventory {v['avg_inventory_value_per_sku'] / base['avg_inventory_value_per_sku'] - 1:+.0%}")
            return 0
        path = Path(a.out) / "proposals.json"
        props = json.loads(path.read_text())
        prop = next((x for x in props if x["id"] == a.proposal_id), None)
        if prop is None:
            print(f"no such proposal: {a.proposal_id}")
            return 1
        if prop["status"] != "proposed":
            print(f"{a.proposal_id} is already {prop['status']}")
            return 1
        prop["status"] = "approved" if a.cmd == "approve" else "rejected"
        path.write_text(json.dumps(props, indent=2))
        print(f"{a.proposal_id} -> {prop['status']} (by {a.by}). Applying it in your ERP/planning system is a separate, human-controlled step.")
        return 0
    except DataError as e:
        print(f"DATA ERROR: {e}")
        return 2


def _recommend(data_dir, out: Path, a, alpha, mc, auto_budget=False) -> int:
    if auto_budget:
        sales, cat, cur_path, budget = data_dir / "sales.csv", data_dir / "catalog.csv", data_dir / "current.csv", None
    else:
        sales, cat, cur_path, budget = a.sales, a.catalog, a.current, a.budget
    skus, notes = load_params(sales, cat)
    current = load_current(cur_path) if cur_path else None
    if auto_budget:                         # demo: spend exactly what the current cover rule spends on safety stock
        budget = sum(p.unit_cost * max(current[p.sku]["reorder_point"] - p.d * p.L, 0) for p in skus)
    recs, props = analyze(skus, current, alpha, budget, mc_reps=mc if current else 0)
    _write(out, recs, props, budget, alpha, notes)
    print(f"{len(recs)} SKUs analysed, {len(props)} change proposals ({sum(p.requires_approval for p in props)} need approval).")
    if budget is not None:
        print(f"Safety-stock budget {budget:,.0f}; recommended investment {sum(r.investment for r in recs):,.0f}.")
    mcs = [r for r in recs if r.mc_current and r.mc_recommended]
    if mcs:
        print(f"Monte Carlo mean fill rate: now {sum(r.mc_current['fill_rate_mean'] for r in mcs) / len(mcs):.1%} -> proposed {sum(r.mc_recommended['fill_rate_mean'] for r in mcs) / len(mcs):.1%}; "
              f"cost now {sum(r.mc_current['cost_mean'] for r in mcs):,.0f} -> proposed {sum(r.mc_recommended['cost_mean'] for r in mcs):,.0f}")
    print(f"Wrote {out / 'report.md'}, proposals.json, recommendations.csv")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
