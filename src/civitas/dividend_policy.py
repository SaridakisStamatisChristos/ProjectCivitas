"""Conservative dividend solvency gate for lifecycle-enabled firms.

The current liquidator scraps all noncash assets at zero salvage. Therefore,
allowing distributions against noncash asset book value could divert scarce
liquid cash from contractual principal creditors. This policy reserves all
outstanding loan principal in cash, *as well as* enforcing positive book equity.
It is deliberately stronger than a conventional corporate dividend test and
must be revisited when real collateral recovery/asset sales are implemented.
"""
from __future__ import annotations


def creditor_protected_dividend(
    *, proposed_cents: int, cash_cents: int, inventory_basis_cents: int,
    capital_basis_cents: int, loan_principal_cents: int,
) -> int:
    """Return largest safe dividend in integer cents, without state mutation.

    D <= max(0, equity), D <= max(0, cash - loan principal),
    where equity = cash + historical-cost tangible assets - principal.
    A zero-salvage liquidator motivates full principal cash reservation.
    """
    values = (proposed_cents, cash_cents, inventory_basis_cents,
              capital_basis_cents, loan_principal_cents)
    if any(type(value) is not int or value < 0 for value in values):
        raise ValueError("dividend policy requires nonnegative integer-cent inputs")
    equity = cash_cents + inventory_basis_cents + capital_basis_cents - loan_principal_cents
    return min(proposed_cents, max(0, equity), max(0, cash_cents - loan_principal_cents))


def validate_treasury_distribution(scenario) -> None:
    """Version 1 applies only to the fixed-identity cash-earnings economy.

    Cash above contributed opening capital is cumulative realized cash
    earnings after distributions only in the absence of other firm funding
    or asset purchases. Reject unsupported modes instead of mislabeling cash
    as accounting profit. No new persistent state or RNG is required.
    """
    raw = scenario.treasury_distribution
    if (type(raw) is not dict or set(raw) != {
            "version", "reserve_periods_bps", "surplus_payout_bps"}
            or type(raw["version"]) is not int or raw["version"] not in (1, 2, 3)
            or type(raw["reserve_periods_bps"]) is not int
            or not 0 <= raw["reserve_periods_bps"] <= 120000
            or type(raw["surplus_payout_bps"]) is not int
            or not 0 <= raw["surplus_payout_bps"] <= 10000):
        raise ValueError("invalid treasury distribution configuration")
    if ((raw['version'] != 3 and (scenario.capital_enabled or scenario.cost_basis_accounting_enabled))
            or (scenario.credit_enabled and raw['version'] == 1) or scenario.firm_lifecycle_enabled
            or scenario.firm_reentry_enabled or scenario.firm_salvage_enabled
            or scenario.firm_identity_mode != "fixed_slot"
            or scenario.firm_entry_mode != "existing_owner"
            or any(getattr(scenario, field) is not None for field in (
                "banking", "fiscal", "world_genesis", "production_network",
                "commodity_catalog", "demography", "life_course", "geography",
                "public_services", "governance", "technology", "social", "societies"))):
        raise ValueError("treasury distribution requires the fixed-firm cash economy")
    if raw["version"] == 2 and (scenario.credit_enabled is not True
            or scenario.credit_interest_bps is not None
            or scenario.creditor_priority_rule != "legacy_fifo"
            or not scenario.household_savings_rate or scenario.savings_emergency_food_enabled
            or scenario.budget_demand != dict(version=2,income_bps=10000,wealth_bps=10000)
            or scenario.resource_extraction_fee_cents_per_unit):
        raise ValueError("treasury distribution v2 requires restricted funded payroll credit")
    if raw["version"] == 3 and (scenario.capital_enabled is not True
            or scenario.cost_basis_accounting_enabled is not True
            or scenario.credit_interest_bps is not None
            or scenario.creditor_priority_rule != "legacy_fifo"
            or scenario.budget_demand != dict(version=2,income_bps=10000,wealth_bps=10000)
            or (scenario.household_savings_rate and scenario.savings_emergency_food_enabled
                and scenario.reserve_savings is None)
            or scenario.resource_extraction_fee_cents_per_unit):
        raise ValueError("treasury distribution v3 requires restricted historical-cost capital economy")


def treasury_dividend(*, cash_cents: int, contributed_cash_cents: int,
                      operating_cost_cents: int, reserve_periods_bps: int,
                      surplus_payout_bps: int) -> int:
    """Cash-surplus distribution after operations, with exact integer cents.

    The reserve uses the just-completed period's observed cash operating cost
    as a forecast proxy, not a trailing mean or a guarantee of future costs.
    Retained cash earnings = cash - initial contributed cash (net of losses
    and earlier distributions). Neither initial equity nor borrowed money
    may be distributed under this cash-only contract.
    """
    values = (cash_cents, contributed_cash_cents, operating_cost_cents,
              reserve_periods_bps, surplus_payout_bps)
    if any(type(x) is not int or x < 0 for x in values):
        raise ValueError("treasury distribution requires nonnegative integers")
    if reserve_periods_bps > 120000 or surplus_payout_bps > 10000:
        raise ValueError("treasury distribution parameter outside bounds")
    reserve = (operating_cost_cents * reserve_periods_bps + 9999) // 10000
    eligible = max(0, cash_cents - max(contributed_cash_cents, reserve))
    return eligible * surplus_payout_bps // 10000


def payroll_credit_enabled(scenario) -> bool:
    return scenario.treasury_distribution is not None and scenario.treasury_distribution["version"] == 2


def debt_protected_treasury_dividend(*, cash_cents: int, principal_cents: int,
                                     contributed_cash_cents: int, operating_cost_cents: int,
                                     reserve_periods_bps: int, surplus_payout_bps: int) -> int:
    """Reserve principal in addition to original treasury floor; no borrowed cash payout."""
    if type(principal_cents) is not int or principal_cents < 0:
        raise ValueError("principal must be nonnegative integer cents")
    if type(cash_cents) is not int or cash_cents < 0:
        raise ValueError("cash must be nonnegative integer cents")
    return treasury_dividend(cash_cents=max(0,cash_cents-principal_cents),
        contributed_cash_cents=contributed_cash_cents,operating_cost_cents=operating_cost_cents,
        reserve_periods_bps=reserve_periods_bps,surplus_payout_bps=surplus_payout_bps)


def capital_treasury_dividend(*, cash_cents: int, principal_cents: int,
                              contributed_cash_cents: int, contributed_capital_cents: int,
                              inventory_basis_cents: int, capital_basis_cents: int,
                              operating_cost_cents: int, reserve_periods_bps: int,
                              surplus_payout_bps: int) -> int:
    """Conservative payout: reserve operating liquidity, principal and opening equity.

    Capital purchases exchange cash for historical-cost assets, not expenses.
    Depreciation and writeoffs affect the book-equity bound. This is a
    synthetic capital-maintenance rule, not a legal dividend opinion.
    """
    values = (cash_cents, principal_cents, contributed_cash_cents,
              contributed_capital_cents, inventory_basis_cents, capital_basis_cents,
              operating_cost_cents, reserve_periods_bps, surplus_payout_bps)
    if any(type(x) is not int or x < 0 for x in values):
        raise ValueError("capital treasury requires nonnegative integer cents")
    liquidity_surplus = debt_protected_treasury_dividend(
        cash_cents=cash_cents, principal_cents=principal_cents,
        contributed_cash_cents=contributed_cash_cents, operating_cost_cents=operating_cost_cents,
        reserve_periods_bps=reserve_periods_bps, surplus_payout_bps=10000)
    equity_surplus = max(0,cash_cents+inventory_basis_cents+capital_basis_cents-principal_cents
                         -contributed_cash_cents-contributed_capital_cents)
    if surplus_payout_bps > 10000:
        raise ValueError("invalid surplus payout")
    return min(liquidity_surplus,equity_surplus)*surplus_payout_bps//10000
