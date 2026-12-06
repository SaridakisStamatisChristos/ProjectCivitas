"""Pure, inspectable alternatives for price and labor-demand feedback.

Designed for analytical toy cases, independent of the monetary ledger.
The historical default is mathematically unchanged. Prices are integer cents.
"""
from __future__ import annotations

import math
from fractions import Fraction


def expected_sales(*, rule: str, period: int, sector_household_demand: float,
                   firm_last_sales: int, sector_last_unmet_per_firm: float) -> float:
    """Units of demand anticipated by a firm before hiring.

    Stationary baseline B = households * demand_probability / firms_in_sector.
    Legacy adaptive A = max(B/4, prior sales + prior sector-unmet/firms).
    Blended is (B + A)/2, after period zero. No new RNG consumption.
    """
    if rule not in {"adaptive", "stationary", "blended"}:
        raise ValueError("invalid hiring expectation rule")
    if period == 0 or rule == "stationary":
        return sector_household_demand
    adaptive = max(sector_household_demand * 0.25,
                   firm_last_sales + sector_last_unmet_per_firm)
    if rule == "adaptive":
        return adaptive
    return (sector_household_demand + adaptive) / 2


def updated_price(*, current: int, stock: int, units_sold: int,
                  excess_threshold: int, adjustment: float, floor: int) -> int:
    """Historical price transition with exact large-integer boundary arithmetic."""
    if not 0 <= adjustment <= 1:
        raise ValueError("price adjustment outside [0,1]")
    if adjustment == 0:
        return max(floor, current) if (stock == 0 and units_sold > 0) or stock > excess_threshold else current
    if current > (1 << 53) - 1:
        q = Fraction(str(adjustment))
        if stock == 0 and units_sold > 0:
            return max(floor, -(-(current * (q.denominator + q.numerator)) // q.denominator))
        if stock > excess_threshold:
            return max(floor, current * (q.denominator - q.numerator) // q.denominator)
        return current
    if stock == 0 and units_sold > 0:
        return max(floor, math.ceil(current * (1 + adjustment)))
    if stock > excess_threshold:
        return max(floor, math.floor(current * (1 - adjustment)))
    return current


def consumption_budget(cash: int, savings: int, *, essential: bool, emergency_access: bool,
                       reserve_cents: int) -> int:
    """Reserve spendable cash for essentials, never move or create money.

    Essential demand can access saving only under the existing emergency rule.
    Nonessential demand may spend only cash above the reserve; a zero reserve
    is the exact historical purchasing-power rule.
    """
    if any(type(x) is not int or x < 0 for x in (cash, savings, reserve_cents)):
        raise ValueError("nonnegative integer cash, saving and reserve required")
    if essential:
        return cash + (savings if emergency_access else 0)
    return max(0, cash - reserve_cents)
