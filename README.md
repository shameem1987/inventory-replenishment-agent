# inventory-replenishment-agent

**Set reorder points and safety stock that respect both demand volatility and supplier unreliability, spend a fixed inventory budget where it earns the most, prove the change with simulation, and hand planners proposals to approve, never silent changes.**

Built on standard inventory theory (continuous-review policies, lead-time-demand variance, the normal loss function) plus a greedy marginal-value allocator, and validated with a day-by-day Monte Carlo simulator. Standard library only, no API key.

```
sales history + catalog -> demand and lead-time estimates -> per-SKU (s, S) policy
   -> allocate safety-stock budget across SKUs by marginal value -> Monte Carlo check vs. current policy
   -> gated change proposals (approval for anything with real working-capital or service risk)
```

## See it work
```bash
python -m replenish.cli demo --out out        # synthetic 30-SKU catalog, then open out/report.md
python -m replenish.cli evaluate              # held-out comparison of policies
```

## Measured results
`evaluate` simulates 90 days of **unseen** demand for 30 SKUs per seed, 8 seeds, 6 replications each, with identical random draws for every policy (common random numbers). The agent is given **exactly the safety-stock money the common cover rule spends**.

| Policy | Margin-weighted fill rate | Cost per SKU (90 days) | Avg inventory value | vs cover rule |
|---|---|---|---|---|
| Cover rule: reorder at (lead time + 3 days) of demand | 98.3% | 1,058 | 7,785 | baseline |
| Textbook: safety stock from demand variance only (ignores supplier variability) | 97.4% | 1,168 | 5,596 | cost +10%, inventory -28% |
| **Agent, allocation only** (same order quantity as the cover rule) | **99.0%** | **886** | 7,760 | **cost -16%, inventory unchanged** |
| **Agent, full** (allocation + EOQ order quantities) | 98.8% | **819** | 5,991 | **cost -23%, inventory -23%** |

Reading it: the third row isolates the allocation effect (same money, same order quantity, better placed). The fourth adds economic order quantities, which mostly reduce cycle stock. The textbook formula looks cheap because it under-protects volatile suppliers, and pays in lost sales.

**Be careful with these numbers.** They come from a simulator whose demand and lead-time processes (Poisson demand with volatility, weekday seasonality, normally distributed lead times) are friendly to the model's assumptions. No policy parameters were tuned on these seeds. Real demand has promotions, trends, intermittency and censored history, so measure on your own data before trusting the magnitude. **Value-weighting is deliberate:** the agent protects high-margin, cheap-to-hold SKUs and gives low-margin, expensive ones less, so a simple average of per-SKU fill rates can dip slightly even when margin-weighted service and cost improve (the demo shows 98.7% to 98.2% on a simple average, with cost down 22%).

## Why the agent wins where it does
- **Variance of lead-time demand** is `L*sd_d^2 + d^2*sd_L^2`. The second term, supplier variability, dominates for unreliable suppliers and is exactly what the textbook shortcut omits. SKUs where it dominates are flagged in the report.
- **Budget allocation** buys safety stock where each unit of money removes the most expected lost margin (greedy marginal analysis; optimal for this separable, convex problem). Tests show it beats an equal-service split at the same budget.

## Use it on your data
```bash
python -m replenish.cli recommend --sales sales.csv --catalog catalog.csv --current current.csv --budget 250000 --out out
```
| File | Columns |
|---|---|
| `sales.csv` | `date` (YYYY-MM-DD), `sku`, `units` (rows for zero-sales days optional; they are zero-filled) |
| `catalog.csv` | `sku`, `lead_time_days`, `lead_time_sd_days`, `unit_cost`, `margin_per_unit` (optional `order_cost`) |
| `current.csv` (optional) | `sku`, `reorder_point`, `order_up_to`: enables comparison, Monte Carlo and proposals |

Without `--budget`, every SKU targets `--service` (default 95% cycle service). Bad rows are skipped **and listed**; missing files or columns stop with a precise message (exit code 2).

## Approvals
`proposals.json` lists changes with `status: proposed`. A change is **low risk** only if it is small, cheap and does not reduce estimated fill rate by more than 1 point; otherwise it needs approval.
```bash
python -m replenish.cli approve P-003 --out out --by "planner.name"
python -m replenish.cli reject  P-004 --out out
```
Nothing is applied automatically. Writing approved parameters into your planning system is a separate, human-controlled integration.

## Limits (read before using)
- **Sales are not demand** when stock-outs happened: history understates true demand. Correct for this before relying on the estimates.
- The policy uses a normal approximation, constant parameters and no promotions, trends or seasonality (the simulator includes weekday seasonality; the estimator does not model it).
- Lead-time mean and spread come from your catalog: keep them current. Margins and costs are business inputs; the allocation is only as good as they are.
- Single echelon, single location, continuous review, lost sales (no backorders). Not a multi-echelon optimizer.

## Tests
`python -m pytest -q`: 18 tests with hand-verified formulas (loss function, lead-time-demand sigma, EOQ), allocation properties (budget, monotonicity, beats equal split), simulation determinism and extremes, proposal gating, CSV validation and a held-out evaluation floor.
