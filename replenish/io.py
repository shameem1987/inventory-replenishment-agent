"""CSV input with validation. Bad input produces a precise error, never a silent wrong answer."""
from __future__ import annotations

import csv
import math
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

from .theory import SkuParams


class DataError(Exception):
    pass


def _rows(path: Path, required: list[str]):
    if not path.exists():
        raise DataError(f"missing file: {path}")
    with path.open(newline="") as f:
        r = csv.DictReader(f)
        missing = [c for c in required if c not in (r.fieldnames or [])]
        if missing:
            raise DataError(f"{path.name}: missing columns {missing}; found {r.fieldnames}")
        yield from enumerate(r, start=2)


def load_params(sales_csv: str | Path, catalog_csv: str | Path, window_days: int = 180) -> tuple[list[SkuParams], list[str]]:
    """Estimate demand mean/sd per SKU from the last `window_days`, zero-filling days with no sales rows."""
    notes: list[str] = []
    by: dict[str, dict[date, float]] = defaultdict(dict)
    last = None
    for i, row in _rows(Path(sales_csv), ["date", "sku", "units"]):
        try:
            d, u = date.fromisoformat(row["date"].strip()), float(row["units"])
            if u < 0:
                raise ValueError("negative units")
        except ValueError as e:
            notes.append(f"{Path(sales_csv).name} line {i}: skipped ({e})")
            continue
        by[row["sku"].strip()][d] = by[row["sku"].strip()].get(d, 0.0) + u
        last = max(last, d) if last else d
    if last is None:
        raise DataError("sales file has no valid rows")
    out = []
    for i, row in _rows(Path(catalog_csv), ["sku", "lead_time_days", "lead_time_sd_days", "unit_cost", "margin_per_unit"]):
        sku = row["sku"].strip()
        try:
            L, sdL, c, m = (float(row[k]) for k in ("lead_time_days", "lead_time_sd_days", "unit_cost", "margin_per_unit"))
            if L <= 0 or c <= 0 or m < 0 or sdL < 0:
                raise ValueError("non-positive lead time or cost, or negative margin or spread")
            k_ = float(row["order_cost"]) if row.get("order_cost") else 25.0
        except ValueError as e:
            notes.append(f"{Path(catalog_csv).name} line {i}: {sku} skipped ({e})")
            continue
        if sku not in by:
            notes.append(f"{sku}: in catalog but has no sales history; skipped")
            continue
        days = [last - timedelta(days=j) for j in range(window_days)]
        xs = [by[sku].get(d, 0.0) for d in days]
        mean = sum(xs) / len(xs)
        sd = math.sqrt(sum((x - mean) ** 2 for x in xs) / (len(xs) - 1))
        if len([d for d in by[sku] if d >= days[-1]]) < window_days * 0.25:
            notes.append(f"{sku}: fewer than 25% of days have sales rows; check that zero-sales days are recorded or truly zero")
        out.append(SkuParams(sku, mean, sd, L, sdL, c, m, k_))
    if not out:
        raise DataError("no SKU could be analysed")
    return out, notes


def load_current(path: str | Path) -> dict[str, dict]:
    cur = {}
    for i, row in _rows(Path(path), ["sku", "reorder_point", "order_up_to"]):
        try:
            cur[row["sku"].strip()] = {"reorder_point": float(row["reorder_point"]), "order_up_to": float(row["order_up_to"])}
        except ValueError:
            raise DataError(f"{Path(path).name} line {i}: reorder_point and order_up_to must be numbers")
    return cur
