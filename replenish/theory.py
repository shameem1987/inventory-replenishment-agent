"""Inventory theory used by the agent. All formulas are standard (continuous review, normal lead-time demand)."""
from __future__ import annotations

import math
from dataclasses import dataclass
from statistics import NormalDist

_N = NormalDist()


def loss_function(z: float) -> float:
    """Standard normal loss G(z) = phi(z) - z * (1 - Phi(z)): expected shortage per unit of sigma."""
    return _N.pdf(z) - z * (1 - _N.cdf(z))


def z_for_service(alpha: float) -> float:
    if not 0.5 <= alpha < 1.0:
        raise ValueError("cycle service level must be in [0.5, 1)")
    return _N.inv_cdf(alpha)


def ltd_sigma(d: float, sd_d: float, L: float, sd_L: float) -> float:
    """Std-dev of demand over the lead time: sqrt(L*sd_d^2 + d^2*sd_L^2). The second term is what textbook shortcuts forget."""
    return math.sqrt(L * sd_d ** 2 + (d * sd_L) ** 2)


def eoq(annual_demand: float, order_cost: float, unit_cost: float, holding_rate: float) -> float:
    h = unit_cost * holding_rate
    return math.sqrt(2 * annual_demand * order_cost / h) if h > 0 and annual_demand > 0 else 1.0


@dataclass
class SkuParams:
    sku: str
    d: float            # mean daily demand
    sd_d: float         # std-dev of daily demand
    L: float            # mean lead time (days)
    sd_L: float         # std-dev of lead time
    unit_cost: float
    margin: float       # lost margin per unit short
    order_cost: float = 25.0
    holding_rate: float = 0.25      # annual holding cost as a share of unit cost

    @property
    def sigma_ltd(self) -> float:
        return ltd_sigma(self.d, self.sd_d, self.L, self.sd_L)

    @property
    def Q(self) -> float:
        return max(eoq(self.d * 365, self.order_cost, self.unit_cost, self.holding_rate), self.d * 3, 1.0)


def policy_for_z(p: SkuParams, z: float) -> dict:
    ss = max(z, 0.0) * p.sigma_ltd
    s = p.d * p.L + ss
    return {"z": round(z, 3), "safety_stock": round(ss, 1), "reorder_point": round(s, 1), "order_up_to": round(s + p.Q, 1), "Q": round(p.Q, 1)}


def expected_cycle_service(p: SkuParams, z: float) -> float:
    return _N.cdf(z)


def expected_fill_rate(p: SkuParams, z: float) -> float:
    """Type-2 service (fill rate) approximation: 1 - sigma*G(z)/Q."""
    return max(0.0, min(1.0, 1 - p.sigma_ltd * loss_function(z) / p.Q))


def allocate_safety_stock(skus: list[SkuParams], budget: float, step: float = 0.05, z_max: float = 3.5) -> dict[str, float]:
    """Greedy marginal analysis: repeatedly buy the z-increment with the best reduction in expected shortage VALUE per currency spent,
    until the safety-stock investment budget is used. Optimal for this separable convex problem."""
    z = {p.sku: 0.0 for p in skus}
    spent = 0.0
    by = {p.sku: p for p in skus}

    def gain(p: SkuParams) -> tuple[float, float]:
        cycles = p.d * 365 / p.Q
        before = p.sigma_ltd * loss_function(z[p.sku]) * cycles * p.margin
        after = p.sigma_ltd * loss_function(z[p.sku] + step) * cycles * p.margin
        cost = p.unit_cost * p.sigma_ltd * step
        return (before - after), cost

    while True:
        best, best_ratio, best_cost = None, 0.0, 0.0
        for p in skus:
            if z[p.sku] + step > z_max or p.sigma_ltd <= 0:
                continue
            g, c = gain(p)
            if c > 0 and spent + c <= budget and g / c > best_ratio:
                best, best_ratio, best_cost = p.sku, g / c, c
        if best is None:
            break
        z[best] += step
        spent += best_cost
    return {k: round(v, 3) for k, v in z.items()}


def investment(skus: list[SkuParams], z: dict[str, float]) -> float:
    return sum(p.unit_cost * z[p.sku] * p.sigma_ltd for p in skus)
