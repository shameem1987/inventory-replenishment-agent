"""Recommend (s, S) policies, quantify the trade-off, and propose gated changes."""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

from . import theory as th
from .sim import TrueSku, demand_series, lead_times, simulate


def true_from_params(p: th.SkuParams) -> TrueSku:
    """Build a simulation model from estimated parameters (used for Monte Carlo checks of a proposed policy)."""
    cv = math.sqrt(max(p.sd_d ** 2 - p.d, 0.0)) / p.d if p.d > 0 else 0.0
    return TrueSku(p.sku, p.d, min(cv, 1.5), p.L, p.sd_L, p.unit_cost, p.margin)


def monte_carlo(p: th.SkuParams, s: float, S: float, reps: int = 30, days: int = 90, seed: int = 0) -> dict:
    t = true_from_params(p)
    fr, cost = [], []
    for r in range(reps):
        rng = random.Random(f"{p.sku}-{seed}-{r}")
        res = simulate(demand_series(t, days, rng), lead_times(t, 40, rng), s, S, t)
        fr.append(res["fill_rate"]); cost.append(res["total_cost"])
    fr.sort()
    return {"fill_rate_mean": round(sum(fr) / reps, 4), "fill_rate_p10": round(fr[max(0, int(reps * 0.1) - 1)], 4), "cost_mean": round(sum(cost) / reps, 2)}


@dataclass
class Proposal:
    id: str
    sku: str
    type: str
    params: dict
    rationale: str
    risk: str
    requires_approval: bool
    status: str = "proposed"


@dataclass
class Recommendation:
    sku: str
    params: th.SkuParams
    policy: dict
    fill_rate_est: float
    investment: float
    current: dict | None = None
    current_fill_rate_est: float | None = None
    mc_recommended: dict | None = None
    mc_current: dict | None = None
    notes: list = field(default_factory=list)


def analyze(skus: list[th.SkuParams], current: dict[str, dict] | None = None, alpha: float = 0.95, budget: float | None = None,
            mc_reps: int = 0) -> tuple[list[Recommendation], list[Proposal]]:
    """If `budget` is given, safety stock is allocated across SKUs optimally under that investment cap; otherwise every SKU targets `alpha`."""
    z = th.allocate_safety_stock(skus, budget) if budget is not None else {p.sku: th.z_for_service(alpha) for p in skus}
    recs, props = [], []
    for p in skus:
        pol = th.policy_for_z(p, z[p.sku])
        rec = Recommendation(p.sku, p, pol, round(th.expected_fill_rate(p, z[p.sku]), 4), round(th.investment([p], z), 2))
        cur = (current or {}).get(p.sku)
        if cur:
            rec.current = cur
            zc = (cur["reorder_point"] - p.d * p.L) / p.sigma_ltd if p.sigma_ltd > 0 else 0.0
            rec.current_fill_rate_est = round(th.expected_fill_rate(p, zc), 4)
        if mc_reps and cur:
            rec.mc_recommended = monte_carlo(p, pol["reorder_point"], pol["order_up_to"], mc_reps)
            rec.mc_current = monte_carlo(p, cur["reorder_point"], cur["order_up_to"], mc_reps)
        if p.sd_L > 0.3 * p.L:
            rec.notes.append("lead time is highly variable: safety stock is dominated by supplier reliability, not demand")
        recs.append(rec)
        if cur and abs(pol["reorder_point"] - cur["reorder_point"]) > 0.10 * max(cur["reorder_point"], 1):
            delta_inv = (pol["safety_stock"] - (cur["reorder_point"] - p.d * p.L)) * p.unit_cost
            drop = (rec.current_fill_rate_est or 0) - rec.fill_rate_est
            risky = delta_inv > 1000 or drop > 0.01 or delta_inv > 0.25 * max(p.unit_cost * p.d * p.L, 1)
            why = f"reorder point {cur['reorder_point']} -> {pol['reorder_point']} (est. fill rate {rec.current_fill_rate_est:.1%} -> {rec.fill_rate_est:.1%}, working capital {delta_inv:+,.0f})"
            props.append(Proposal(f"P-{len(props) + 1:03d}", p.sku, "update_reorder_point", pol, why, "medium" if risky else "low", risky))
    return recs, props
