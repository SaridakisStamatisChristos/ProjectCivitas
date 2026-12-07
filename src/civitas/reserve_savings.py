"""C3: capped noninterest-bearing household cash reserves, no credit."""
from __future__ import annotations

I64_MAX = (1 << 63) - 1


def validate_reserve_savings(c):
    p = c.reserve_savings
    if (type(p) is not dict or set(p) != {"version", "target_cents", "withdrawal"}
            or type(p["version"]) is not int or p["version"] != 1
            or type(p["withdrawal"]) is not bool
            or (p["target_cents"] is not None and
                (type(p["target_cents"]) is not int or not 1 <= p["target_cents"] <= I64_MAX))
            or (p["target_cents"] is None and p["withdrawal"])):
        raise ValueError("invalid reserve savings policy")
    # None target is the explicit unbounded locked diagnostic only.
    if (type(c.household_savings_rate) not in (int,float)
            or not 0 < c.household_savings_rate <= 1
            or c.savings_emergency_food_enabled is not p["withdrawal"]
            or c.capital_maintenance is None
            or c.capital_demand_feedback is not None
            or c.credit_enabled or c.price_adjustment != 0
            or c.budget_demand != dict(version=2,income_bps=10000,wealth_bps=10000)
            or c.savings_essential_sector != "food"
            or not any(getattr(q,"name",None) == "food" for q in c.sectors)):
        raise ValueError("reserve savings requires unlevered fixed-price capital maintenance and matched withdrawal flag")


def bounded_deposit(proposed, saved, target, withdrawn):
    """Cap a cash/income-bounded deposit; never redeposit in a withdrawal period."""
    if any(type(x) is not int or x < 0 for x in (proposed,saved,withdrawn)):
        raise ValueError("invalid reserve amount")
    if target is not None and (type(target) is not int or not 1 <= target <= I64_MAX):
        raise ValueError("invalid reserve target")
    if withdrawn:
        return 0
    return proposed if target is None else min(proposed,max(0,target-saved))
