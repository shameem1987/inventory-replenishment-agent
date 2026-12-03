# Guide

## 1. Run the demo
```powershell
git clone https://github.com/shameem1987/inventory-replenishment-agent.git
cd inventory-replenishment-agent
python -m replenish.cli demo --out out
start out\report.md
```
Python 3.10+, no dependencies. Use `py` on Windows if `python` is not found.

## 2. Read the report
1. **Recommended policies:** reorder point, order-up-to level, safety stock, estimated fill rate per SKU. Rows are sorted by investment.
2. **Monte Carlo check:** simulated fill rate and cost, current policy versus proposed, on a 90-day horizon from fitted demand.
3. **Proposed changes:** each with the reason and risk. Low-risk items are small and cheap; everything else needs approval.
4. **Assumptions:** read these, especially the stock-out censoring warning.

## 3. Use your own data
Prepare `sales.csv`, `catalog.csv` and optionally `current.csv` (schemas in the README). Then:
```powershell
python -m replenish.cli recommend --sales sales.csv --catalog catalog.csv --current current.csv --budget 250000 --out out
```
Choose the budget as the money you are willing to hold as safety stock. Try two or three budgets and compare the Monte Carlo tables: the marginal value of money drops quickly past a point.

## 4. Decide and record
```powershell
python -m replenish.cli approve P-001 --out out --by "your.name"
```
Only approved proposals should flow to your planning system.

## 5. Check that the method works for you
Backtest: fit on the first part of your history, simulate or replay the rest, and compare against your current policy. `python -m replenish.cli evaluate` shows the method on synthetic data first.

## Troubleshooting
| Symptom | Cause and fix |
|---|---|
| `DATA ERROR ... missing columns` | CSV header mismatch; check spelling and case |
| "fewer than 25% of days have sales rows" | Zero-sales days may be missing: that is fine only if they are truly zero |
| Recommended stock looks very high | Check lead-time spread: a large `lead_time_sd_days` is the usual cause |
| Estimated fill rate differs from the Monte Carlo table | The analytic estimate is approximate; trust the simulation |
