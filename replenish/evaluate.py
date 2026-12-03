"""Compare policies on HELD-OUT demand: same random draws for every policy (common random numbers)."""
from __future__ import annotations

import random
from statistics import mean

from . import theory as th
from .sim import TrueSku, demand_series, estimate, lead_times, simulate


def make_catalog(seed: int, n: int = 30) -> list[TrueSku]:
    rng = random.Random(seed)
    out = []
    for i in range(n):
        L = rng.choice([3, 5, 7, 10, 14, 21])
        reliable = rng.random() < 0.6
        out.append(TrueSku(f"SKU-{i:03d}", base=rng.choice([2, 5, 12, 30, 60]), cv=rng.uniform(0.15, 0.6), L=L,
                           sd_L=L * (rng.uniform(0.05, 0.15) if reliable else rng.uniform(0.35, 0.6)),
                           unit_cost=round(rng.uniform(3, 60), 2), margin=round(rng.uniform(2, 25), 2)))
    return out


def policies(p: th.SkuParams, budget_z: float | None, z_agent: float | None, alpha: float = 0.95) -> dict[str, tuple[float, float]]:
    s_h = (p.L + 3) * p.d                                         # common rule of thumb: lead time + 3 days of cover
    textbook_ss = th.z_for_service(alpha) * p.sd_d * (p.L ** 0.5)  # ignores lead-time variability
    s_t = p.d * p.L + textbook_ss
    out = {"cover rule (lead time + 3 days)": (s_h, s_h + 14 * p.d), "textbook (ignores lead-time variability)": (s_t, s_t + p.Q)}
    if z_agent is not None:
        pol = th.policy_for_z(p, z_agent)
        out["agent safety stock, cover-rule order qty (isolates allocation)"] = (pol["reorder_point"], pol["reorder_point"] + 14 * p.d)
        out["agent (full variance + budget allocation)"] = (pol["reorder_point"], pol["order_up_to"])
    return out


def run(seeds: list[int], n_skus: int = 30, history_days: int = 180, horizon: int = 90, reps: int = 8) -> dict:
    agg: dict[str, dict[str, list[float]]] = {}
    for seed in seeds:
        cat = make_catalog(seed, n_skus)
        est = []
        for t in cat:
            rng = random.Random(f"hist-{seed}-{t.sku}")
            est.append(estimate(t, demand_series(t, history_days, rng), lead_times(t, 12, rng)))
        # budget = exactly what the cover rule spends on safety stock (3 days of demand): same money, allocated differently
        budget = sum(p.unit_cost * 3 * p.d for p in est)
        z = th.allocate_safety_stock(est, budget)
        results: dict[str, dict[str, float]] = {}
        for t, p in zip(cat, est):
            for name, (s, S) in policies(p, None, z[p.sku]).items():
                for r in range(reps):
                    rng = random.Random(f"future-{seed}-{t.sku}-{r}")
                    res = simulate(demand_series(t, horizon, rng), lead_times(t, 40, rng), s, S, t)
                    acc = results.setdefault(name, {"demand": 0.0, "served": 0.0, "cost": 0.0, "inv": 0.0})
                    d_total = res["stockout_units"] / (1 - res["fill_rate"]) if res["fill_rate"] < 1 else None
                    rng2 = random.Random(f"future-{seed}-{t.sku}-{r}")
                    dd = sum(demand_series(t, horizon, rng2))
                    acc["demand"] += dd * t.margin; acc["served"] += (dd - res["stockout_units"]) * t.margin
                    acc["cost"] += res["total_cost"]; acc["inv"] += res["avg_on_hand_value"]
        for name, a in results.items():
            m = agg.setdefault(name, {"fill_rate": [], "cost": [], "inv": []})
            m["fill_rate"].append(a["served"] / a["demand"]); m["cost"].append(a["cost"] / (n_skus * reps)); m["inv"].append(a["inv"] / (n_skus * reps))
    return {"seeds": seeds, "n_skus": n_skus,
            "policies": {k: {"margin_weighted_fill_rate": round(mean(v["fill_rate"]), 4), "cost_per_sku_90d": round(mean(v["cost"]), 1),
                             "avg_inventory_value_per_sku": round(mean(v["inv"]), 1),
                             "fill_rate_by_seed": [round(x, 3) for x in v["fill_rate"]]} for k, v in agg.items()}}
