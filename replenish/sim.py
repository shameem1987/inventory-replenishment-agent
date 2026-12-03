"""Day-by-day inventory simulation with common random numbers (same demand and lead-time draws for every policy)."""
from __future__ import annotations

import math
import random
from dataclasses import dataclass

from .theory import SkuParams

WEEKDAY = [1.15, 1.05, 1.0, 1.0, 1.1, 0.9, 0.8]


def poisson(rng: random.Random, lam: float) -> int:
    if lam > 30:                                   # normal approximation keeps this fast and unbiased enough for large rates
        return max(0, int(round(rng.gauss(lam, math.sqrt(lam)))))
    l, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rng.random()
        if p <= l:
            return k
        k += 1


@dataclass
class TrueSku:
    """The ground truth that generates demand. Policies only ever see estimates built from history."""
    sku: str
    base: float
    cv: float           # day-to-day volatility of the demand rate
    L: float
    sd_L: float
    unit_cost: float
    margin: float


def demand_series(t: TrueSku, days: int, rng: random.Random) -> list[int]:
    return [poisson(rng, max(0.0, t.base * WEEKDAY[i % 7] * max(0.1, rng.gauss(1, t.cv)))) for i in range(days)]


def lead_times(t: TrueSku, n: int, rng: random.Random) -> list[int]:
    return [max(1, int(round(rng.gauss(t.L, t.sd_L)))) for _ in range(n)]


def simulate(demand: list[int], lts: list[int], s: float, S: float, true: TrueSku, order_cost: float = 25.0,
             holding_rate: float = 0.25) -> dict:
    on_hand, pipeline, k = S, [], 0                # start the horizon fully stocked
    total_d = served = 0
    holding = 0.0
    orders = 0
    for day, d in enumerate(demand):
        arrived = [q for (t, q) in pipeline if t == day]
        on_hand += sum(arrived)
        pipeline = [(t, q) for (t, q) in pipeline if t != day]
        sold = min(on_hand, d)
        on_hand -= sold
        total_d += d
        served += sold
        position = on_hand + sum(q for _, q in pipeline)
        if position <= s:
            q = S - position
            pipeline.append((day + lts[k % len(lts)], q))
            k += 1
            orders += 1
        holding += on_hand * true.unit_cost * holding_rate / 365
    lost = total_d - served
    return {"fill_rate": served / total_d if total_d else 1.0, "avg_on_hand_value": holding / (true.unit_cost * holding_rate / 365 * len(demand)) * true.unit_cost,
            "holding_cost": holding, "order_cost": orders * order_cost, "lost_margin": lost * true.margin,
            "total_cost": holding + orders * order_cost + lost * true.margin, "stockout_units": lost}


def estimate(t: TrueSku, history: list[int], observed_L: list[int]) -> SkuParams:
    """What a planner can know: mean and spread of historical demand and of observed lead times."""
    n = len(history)
    d = sum(history) / n
    sd = math.sqrt(sum((x - d) ** 2 for x in history) / max(n - 1, 1))
    L = sum(observed_L) / len(observed_L)
    sdL = math.sqrt(sum((x - L) ** 2 for x in observed_L) / max(len(observed_L) - 1, 1))
    return SkuParams(t.sku, d, sd, L, sdL, t.unit_cost, t.margin)
