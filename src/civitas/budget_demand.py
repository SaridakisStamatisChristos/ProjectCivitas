"""Opt-in cash-only income/wealth consumption budget."""
def validate_budget_demand(c):
    raw = c.budget_demand
    if (type(raw) is not dict or set(raw) != {"version", "income_bps", "wealth_bps"}
            or type(raw["version"]) is not int or raw["version"] not in (1, 2)
            or any(type(raw[k]) is not int or not 0 <= raw[k] <= 10000
                   for k in ("income_bps", "wealth_bps"))):
        raise ValueError("invalid budget demand configuration")
    if (c.treasury_distribution is None
            or c.discretionary_cash_reserve_cents or c.restrict_household_sales
            or c.buyer_price_information != "full"):
        raise ValueError("budget demand requires unrestricted cash-only treasury economy")
    # E6 permits only the frozen full-cash incremental rule with the
    # existing end-period savings transfer, no access to the saved stock.
    if c.household_savings_rate and (
            raw["version"] != 2 or raw["income_bps"] != 10000
            or raw["wealth_bps"] != 10000 or (c.savings_emergency_food_enabled and c.reserve_savings is None)):
        raise ValueError("budget demand savings requires full-cash incremental demand without emergency withdrawal")


def allocate_budgets(*, opening_cash, disposable_income, available_cash,
                     eligible, weights, income_bps, wealth_bps):
    """Split a cash-bounded integer budget over activated sectors.

    Sector weights are initial reference prices, not current prices.
    Unspent allocations remain household cash; no borrowing or money creation.
    The final eligible sector receives the rounding residual.
    """
    result = [[0] * len(available_cash) for _ in weights]
    for h in range(len(available_cash)):
        cash = int(available_cash[h])
        budget = min(cash, (max(0, int(disposable_income[h])) * income_bps
                           + int(opening_cash[h]) * wealth_bps) // 10000)
        active = [k for k in range(len(weights)) if eligible[k][h]]
        if not active:
            continue
        total = sum(weights[k] for k in active)
        allocated = 0
        for k in active[:-1]:
            amount = budget * weights[k] // total
            result[k][h] = amount
            allocated += amount
        result[active[-1]][h] = budget - allocated
    return result


def incremental_enabled(c):
    return c.budget_demand is not None and c.budget_demand["version"] == 2


def extra_budgets(*, opening_cash, prior_dividends, current_income, first_spending,
                  available_cash, eligible, weights, income_bps, wealth_bps):
    """Residual discretionary budget after all legacy first-unit purchases.

    Prior dividends are treated as income once, not also as opening wealth.
    No extra budget is required for baseline purchases.
    """
    residual = [
        min(int(cash), max(0, ((max(0, int(income)) + int(dividend)) * income_bps
            + max(0, int(opening) - int(dividend)) * wealth_bps) // 10000 - int(spent)))
        for opening, dividend, income, spent, cash in zip(
            opening_cash, prior_dividends, current_income, first_spending, available_cash, strict=True)
    ]
    return allocate_budgets(opening_cash=residual, disposable_income=[0]*len(residual),
        available_cash=residual, eligible=eligible, weights=weights,
        income_bps=0, wealth_bps=10000)
