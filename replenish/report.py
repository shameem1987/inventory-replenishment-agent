from __future__ import annotations


def to_markdown(recs, props, budget: float | None, alpha: float, notes: list[str]) -> str:
    inv = sum(r.investment for r in recs)
    L = ["# Replenishment recommendations", "",
         f"**SKUs:** {len(recs)}. **Safety-stock investment:** {inv:,.0f}" + (f" (budget {budget:,.0f}, allocated by marginal value)" if budget is not None else f" (every SKU targets {alpha:.0%} cycle service)"),
         f"**Proposed changes:** {len(props)} ({sum(p.requires_approval for p in props)} need approval).", ""]
    if notes:
        L += ["## Data notes", ""] + [f"- {n}" for n in notes] + [""]
    L += ["## Recommended policies", "", "| SKU | Reorder point | Order up to | Safety stock | Est. fill rate | Note |", "|---|---|---|---|---|---|"]
    for r in sorted(recs, key=lambda r: -r.investment):
        L.append(f"| {r.sku} | {r.policy['reorder_point']} | {r.policy['order_up_to']} | {r.policy['safety_stock']} | {r.fill_rate_est:.1%} | {'; '.join(r.notes)} |")
    with_mc = [r for r in recs if r.mc_current and r.mc_recommended]
    if with_mc:
        L += ["", "## Monte Carlo check (90 days, fitted demand model)", "", "| SKU | Fill rate now | Fill rate proposed | Cost now | Cost proposed |", "|---|---|---|---|---|"]
        for r in with_mc[:25]:
            L.append(f"| {r.sku} | {r.mc_current['fill_rate_mean']:.1%} | {r.mc_recommended['fill_rate_mean']:.1%} | {r.mc_current['cost_mean']:,.0f} | {r.mc_recommended['cost_mean']:,.0f} |")
    if props:
        L += ["", "## Proposed changes (nothing is applied automatically)", ""]
        L += [f"- `{p.id}` **{p.sku}** ({p.risk} risk{', approval required' if p.requires_approval else ''}): {p.rationale}" for p in props]
    L += ["", "## Assumptions and limits", "",
          "- Demand is estimated from sales history. **Sales understate demand during stockouts**; if history includes many stockouts, true demand is higher.",
          "- Normal approximation of lead-time demand; weekday seasonality and promotions are not modelled in the policy (they are in the simulator).",
          "- Lead-time mean and spread come from your catalog; keep them current. Service targets and margins are business inputs.",
          "- Estimated fill rates are analytic approximations; the Monte Carlo table is the better guide."]
    return "\n".join(L) + "\n"
