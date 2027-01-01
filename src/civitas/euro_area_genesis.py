"""R1 euro-area genesis: build a CIVITAS scenario whose opening economy has
euro-area proportions.

The builder solves for real quantities (household and government final goods,
investment goods, public and private employment) so that, at the declared
prices, the planned expenditure shares of absorption and the employment rate
equal the sourced euro-area targets in ``euro_area_targets_v1.json``. Opening
stocks (household wealth distribution, firm cash, sovereign debt) are sized from
the same targets. Every number is either

* **sourced** -- read from the target file, or
* **assumption** -- a declared modelling choice recorded in ``ASSUMPTIONS``
  with its reason (units, granularity, or a figure not yet sourced).

This module only *builds a scenario*. It runs nothing, forces nothing and adds
no money after genesis; every period afterwards is the ordinary audited engine.
Planned flows are genesis plans, not targets the engine is pushed towards.
"""
from __future__ import annotations

import math
from dataclasses import replace
from importlib import resources
from pathlib import Path

import numpy as np

from civitas.macro_closure import growth
from civitas.model import Scenario
from civitas.reality_gap import load_targets, target_value

PERIODS_PER_YEAR = 4

ASSUMPTIONS = {
    "household_size": (2, "two workers per household; euro-area average household size not yet sourced"),
    "labour_force_only": (True, "every agent is a labour-force member (participation 1); population outside "
                                "the labour force is not modelled"),
    "productivity_units_per_worker": (10, "unit choice so one household can buy several final goods per quarter"),
    "wage_cents_per_worker_quarter": (1000, "unit choice; one model cent is an abstract currency unit"),
    "prices_cents": ((170, 340, 520), "raw/part/final opening quotes: cumulative labour cost 100/200/300 plus "
                                     "markups, labour share of final value about 0.58 (labour share unsourced)"),
    "public_wage_share_of_government_consumption": (0.5, "split of government final consumption between public "
                                                          "wages and purchased goods; not yet sourced"),
    "household_share_of_broad_money": (0.6, "share of opening deposits held by households versus firms; "
                                            "not yet sourced"),
    "liquid_wealth_gini_equals_net_wealth_gini": (True, "the sourced 0.73 is a net-wealth Gini; it is applied "
                                                        "to opening deposits as an approximation"),
    "bank_capital_ratio_bps": (1050, "minimum book-capital ratio for lending (Basel-style 10.5%); assumption"),
    "bank_reserve_ratio_bps": (100, "minimum reserve ratio 1% (ECB minimum reserve requirement); assumption"),
    "capital_output_per_unit": (1, "smallest integer capital-output ratio the engine allows; capital is therefore "
                                   "cheaper relative to output than in national accounts, which is why depreciation "
                                   "is a calibrated free parameter"),
    "loan_terms": ("40-quarter term, 2.5% of principal repaid per quarter", "long-term corporate credit; assumption"),
    "input_aware_hiring_off": (True, "input-aware hiring is implemented and tested but off: in a matched test it "
                                     "raised unemployment (0.40 to 0.53) and created a two-quarter supply-chain cycle"),
    "transfer_recipients": (0.3, "social transfers go to the 30% of households with the lowest wages; assumption"),
    "loan_rate_bps_per_quarter": (110, "about 4.5% a year; NFC lending rate not yet sourced"),
    "wage_tax_wedge": ("income tax 25%/40% (household wages above 1000 cents) plus 10% social contribution, "
                       "about 42% for a two-earner household", "engine taxes wages only; VAT, corporate and "
                       "property tax bases are not modelled, so revenue/GDP cannot reach the euro-area level"),
    "treasury_cash_management": ("bond proceeds are held at the central bank and a fixed amount is moved to the "
                                 "Treasury's commercial account each quarter", "deficit financing mechanism"),
    "legacy_savings_rate": (0.0, "the fixed 25% income-to-savings transfer of the template is switched off: "
                                 "the R2 budget rule already decides saving, and unspent income stays as deposits"),
}


def quarterly_rate_bps(annual: float) -> int:
    """Per-quarter rate equivalent to an annual rate by compounding, in bps."""
    return round(((1 + annual) ** (1 / PERIODS_PER_YEAR) - 1) * 10000)


def lognormal_sigma_for_gini(gini: float) -> float:
    """Lognormal shape whose Gini coefficient equals ``gini`` (G = 2*Phi(sigma/sqrt2) - 1)."""
    if not 0 < gini < 1:
        raise ValueError("Gini must be in (0, 1)")
    from statistics import NormalDist
    return math.sqrt(2) * NormalDist().inv_cdf((gini + 1) / 2)


def wealth_vector(seed: int, households: int, total: int, gini: float) -> list[int]:
    """Deterministic lognormal opening wealth summing exactly to ``total`` cents."""
    rng = np.random.default_rng(np.random.SeedSequence([seed, 4021]))
    raw = rng.lognormal(0.0, lognormal_sigma_for_gini(gini), households)
    cents = np.floor(raw / raw.sum() * total).astype(np.int64)
    remainder = total - int(cents.sum())
    order = np.argsort(-(raw / raw.sum() * total - cents), kind="stable")
    cents[order[:remainder]] += 1
    return [int(x) for x in cents]


def plan(households: int, targets: dict | None = None, unit: int = 1, trade: dict | None = None) -> dict:
    """Solve genesis-planned quarterly flows from targets and assumptions."""
    t = load_targets() if targets is None else targets
    labour = households * ASSUMPTIONS["household_size"][0]
    employment = round(labour * (1 - target_value(t, "unemployment_rate")))
    cs, gs, is_ = (target_value(t, k) for k in ("consumption_share_of_absorption",
                                                "government_consumption_share_of_absorption",
                                                "investment_share_of_absorption"))
    q, (pr, pp, pf), imports = trade_technology(unit, t, trade)
    w = unit * ASSUMPTIONS["wage_cents_per_worker_quarter"][0]
    pub = ASSUMPTIONS["public_wage_share_of_government_consumption"][0]
    # Per unit of absorption T: x final for households, g final for government,
    # k parts for investment, public workers; total employment equals target.
    # e exported final goods, worth as much as the imported inputs: trade starts balanced.
    x, g, k, public = cs / pf, gs * (1 - pub) / pf, is_ / pp, gs * pub / w
    e = 3 * imports * (x + g) + 2 * imports * k
    e /= pf - 3 * imports
    per_t = (3 * (x + g + e) + 2 * k) / q + public
    T = employment / per_t
    out = dict(labour_force=labour, employment=employment, absorption_cents=round(T),
               household_final_units=round(x * T), government_final_units=round(g * T),
               investment_part_units=round(k * T), public_workers=round(public * T))
    if trade:
        out["export_final_units"] = round(e * T)
    out["final_output_units"] = out["household_final_units"] + out["government_final_units"] + out.get("export_final_units", 0)
    out["part_output_units"] = out["final_output_units"] + out["investment_part_units"]
    out["raw_output_units"] = out["part_output_units"]
    out["private_workers"] = employment - out["public_workers"]
    return out


FREE_PARAMETERS = {
    # name: (default, low, high, meaning). Calibration (R4) may move only these,
    # only inside these bounds; everything else is sourced or a fixed assumption.
    "mpc_income_mid_bps": (8400, 6500, 9800, "centre of the income-propensity range (width +/-1400 bps, clipped)"),
    "mpc_wealth_mid_bps": (225, 25, 800, "centre of the wealth-propensity range per quarter (width +/-175 bps)"),
    "capacity_headroom": (1.25, 1.0, 1.6, "opening capacity relative to genesis-planned output"),
    "dividend_share": (0.5, 0.1, 0.95, "share of operating surplus paid to owners"),
    "wage_unemployment_gain_bps": (1000, 0, 3000, "wage response to the unemployment rate"),
    "benefit_replacement": (0.4, 0.1, 0.7, "unemployment benefit per worker as share of the wage"),
    "capital_depreciation_per_quarter": (0.05, 0.01, 0.12, "physical depreciation of capital goods per quarter"),
    "income_smoothing_bps": (3000, 1000, 10000, "weight of current income in households' permanent-income "
                                                "memory (10000 = no smoothing)"),
    "social_transfer_share": (0.2, 0.0, 0.5, "share of wage-tax revenue paid as social transfers"),
    "indirect_tax_cents_per_unit": (22, 0, 60, "per-unit tax on all output (VAT/production-tax proxy) through the "
                                               "engine's audited per-unit resource fee; 22 is about 13% of the "
                                               "final-good price across the three production stages"),
}


THRIFT_SPREAD_BPS = (2500, 175)  # half-width of income and wealth propensities when thrift follows wealth
# The propensity is solved for equal wages; transfers, layoffs and whole-unit purchases make
# actual spending differ a little. This single offset is calibrated (see the checkpoint).
THRIFT_CORRECTION_BPS = 0

TRADE = {
    # Openness of the closed-rules genesis. ``energy_share`` is the euro area's energy trade deficit in
    # 2021, 1.9% of GDP (ECB Economic Bulletin 6/2023); energy was 10.1% of all imports in
    # late 2021 (ECB Economic Bulletin 3/2022), which gives total imports. Trade starts balanced.
    "energy_share": 0.019, "import_share": 0.19,
    "opening_quarters": 1.0,  # of exports, held abroad as working balance (assumption)
}

CLOSURE_RULES = {
    # Declared behaviour of the closed genesis (``closure=True``). None of these is
    # sourced; each is a round-number assumption, separately removable by passing
    # ``closure={"rule": None}``.
    "disposable_income_budget": True,
    "opening_investment_plan": True,
    "unfilled_orders_signal": True,
    "public_goods_priority": True,
    "owner_wealth_share_bps": 2000,
    "thrift_by_wealth": True,
    "no_prepayment": True,
    "split_input_orders": True,
    "orderly_liquidation": True,
    "fund_whole_batch": True,
    "price_elasticity": 3,
    # Set after the first interest-rate test, in which investment fell too much and household
    # spending rose: half a percent of spending for each point a year on the policy rate.
    "spending_rate_response_bps": 50,
    "energy_surcharge_bps": 10000,  # energy is sold at spot prices; added after the first 2022 test
    "own_normal_stock": True,
    "homes_apart": True,
    "spread_rounding": True,
    "labour_hoarding_bps": 7500,
    # Saving rates in advanced economies rose 2.3 points from 2007 to 2009, two fifths of it out of fear for
    # incomes (Mody, Ohnsorge and Sandri, IMF WP 12/42), while unemployment rose by roughly 2.5 points (approximate, not looked up).
    "unemployment_caution_bps": 40,
    # 18% of small firms' loan requests were refused in late 2009 (ECB SAFE survey), with output about 6% below trend.
    "loan_refusal_bps": 300,
    "inherit_customers": True,
    "arrears_limit_quarters": 2,
    # Weighted by jobs, not by companies: insolvencies threaten roughly half a percent of western
    # European jobs a year, and each company here stands for an equal share of them.
    "accidents": {"quarterly_hazard_bps": 15},
    "staggered_loans": True,  # genesis option: opening company loans have mixed ages
    "price_band_bps": 1000,
    "basket_units": 8,  # one visit buys what was one whole good before goods were made smaller
    "low_stock_raises_price": True,
    "fair_input_rationing": True,
    "stock_adjustment_bps": 2500,
    "capital_adjustment_bps": 1000,
    # Sizes set so that quarterly consumption and investment growth vary about as much as in
    # euro-area data for 2000-2019 (0.34% and 2.4%); see the checkpoint.
    "confidence": {"persistence_bps": 9000, "consumption_sd_bps": 75, "investment_sd_bps": 500},
    "trade": TRADE,  # genesis option, with foreign_shocks: the external sector and its shocks
    "foreign_shocks": {"recycling_bps": 1000, "energy_persistence_bps": 9000, "energy_sd_bps": 3000,
                       "demand_persistence_bps": 9000, "demand_sd_bps": 300},
    "credit_spread": {"persistence_bps": 9000, "sd_bps": 12},  # about 0.5 points a year
    "firm_efficiency": {"persistence_bps": 9700, "sd_bps": 1000},
    "housing_share": 0.26,  # genesis option: share of investment that is homes bought by households
    "debt_rule": {"yearly_correction_bps": 500},  # reference: debt that the sourced deficit keeps constant on trend
    "household_bonds": True,  # genesis option: savers hold the public debt that banks do not
    "firm_entry": True,  # genesis option
    "entry_utilisation_bps": 8500,  # about the rate at which plant runs in normal times
    "monetary_rule": True,  # genesis option: Taylor rule instead of a fixed policy rate
    "trend": {"productivity_bps": 25, "inflation_target_bps": 50},  # about 1% and 2% a year
    "wage_slack": {"normal_unemployment_bps": 650},  # the sourced unemployment rate
    "payout": {"liquidity_quarters_bps": 20000, "excess_payout_bps": 5000,
               "min_equity_bps": 2500},  # liquidity solved from the plan
    "bank_payout": {"capital_target_bps": 2000, "excess_payout_bps": 2500},  # target solved from sourced stocks
    "investment_finance": {"debt_share_bps": 6000, "user_cost_elasticity_bps": 3000,
                           "reference_rate_bps": 110, "depreciation_bps": 150},  # about 6% a year; model capital wears
    # faster only because it is counted in single goods
}


class SolvedParameters(dict):
    """Parameters solved from the plan; calibration bounds do not apply to them."""


# Goods in the closed genesis are this many times smaller and cheaper. A household otherwise
# buys about three whole goods a quarter, and rounding alone moves total consumption by 1%,
# three times its real quarterly variation.
GOODS_SPLIT = 8


# Quarters of sales a firm in the closed genesis wants in stock after production. One quarter is
# the technical minimum, because goods are sold from last quarter's stock; the rest is safety stock.
# Without it every supplier sold out each quarter, and more investment meant fewer final goods.
STOCK_QUARTERS = 1.25

# What a failed company's stock and plant fetch, as a share of their price new. Kermani and Ma
# (2023) put the liquidation value of US firms' plant and equipment at about a third of book value.
SALVAGE_BPS = 3500

# Taylor's (1993) weights, reached gradually: 20% of the way each quarter. The rule estimated for the
# euro area in the ECB's New Area-Wide Model II (as reported by BNP Paribas, June 2024: inertia 0.93,
# 2.93 on inflation, 0.032 on the output gap) was tried first. Firms and households here look back,
# not ahead, and with that rule's tiny output weight one development run stagnated for ten years.
MONETARY_RULE = dict(inflation_gain_bps=15000, output_gain_bps=1250, inflation_periods=4, inertia_bps=8000)

# Quarters over which a company loan in the closed genesis is repaid in equal parts.
LOAN_TERM = 80


def trade_technology(unit, targets, trade):
    """Output per worker, prices and import cost per unit. Prices rise by the imports embodied
    in each stage, so domestic margins per unit are those of the closed economy."""
    q, prices = technology(unit)
    if not trade:
        return q, prices, 0
    cs, gs, is_ = (target_value(targets, k) for k in ("consumption_share_of_absorption",
                   "government_consumption_share_of_absorption", "investment_share_of_absorption"))
    pub, m = ASSUMPTIONS["public_wage_share_of_government_consumption"][0], 0.0
    for _ in range(200):
        pp, pf = prices[1] + 2 * m, prices[2] + 3 * m
        units = 3 * (cs + gs * (1 - pub) + trade["import_share"]) / pf + 2 * is_ / pp
        m = trade["import_share"] / units
    m = round(m)
    return q, (prices[0] + m, prices[1] + 2 * m, prices[2] + 3 * m), m


def technology(unit):
    """Output per worker and prices, in this genesis's goods and money units."""
    split = 1 if unit == 1 else GOODS_SPLIT
    prices = ASSUMPTIONS["prices_cents"][0]
    return split * ASSUMPTIONS["productivity_units_per_worker"][0], tuple(unit * x // split if split > 1 else unit * x for x in prices)


def unit_tax(unit, params):
    return round(unit * _free(params, "indirect_tax_cents_per_unit") / (1 if unit == 1 else GOODS_SPLIT))


# Quarters of running cost (wages, taxes, imports, intermediate goods) that firms hold in cash.
# They pay all of it before the quarter's sales come in, so less than one stops production.
CASH_QUARTERS = 1.2


def household_money_share(p, t, params, unit, trade):
    """Households' share of opening deposits: what firms do not need as working cash."""
    if unit == 1:
        return ASSUMPTIONS["household_share_of_broad_money"][0]
    q, prices, imports = trade_technology(unit, t, trade)
    base = unit * ASSUMPTIONS["wage_cents_per_worker_quarter"][0] / q + unit_tax(unit, params) + imports
    outputs = (p["raw_output_units"], p["part_output_units"], p["final_output_units"])
    cost = sum(o * (base + up) for o, up in zip(outputs, (0, *prices[:2]), strict=True))
    broad = target_value(t, "broad_money_to_annual_output") * PERIODS_PER_YEAR * p["absorption_cents"]
    return max(0.3, 1 - CASH_QUARTERS * cost / broad)


def loan_ages(term, g, step=8):
    """Opening company loans as they would stand if firms had always borrowed a little more
    each quarter: remaining terms and amounts, and debt per unit of new lending."""
    left = [(1 - a / term) / (1 + g) ** a for a in range(term)]
    rows = [{"term": term - a - step // 2, "weight": round(10**6 * sum(left[a:a + step]))} for a in range(0, term, step)]
    return rows, sum(left)


def bond_yield(unit):
    """Average yearly interest on public debt. Closed genesis: 1.9% of GDP of interest spending in
    2025 (Eurosystem projections) on the sourced debt of 87.3% of GDP. The R-series assumed 3.75%."""
    return 0.0375 if unit == 1 else 0.019 / 0.873


def other_public_debt(p, t):
    """Sourced public debt that banks do not hold (insurers, funds, households, non-residents)."""
    return PERIODS_PER_YEAR * p["absorption_cents"] * (target_value(t, "government_debt_to_annual_output")
                                                       - target_value(t, "government_debt_held_by_mfis_to_annual_output"))


def closed_parameters(p: dict, t: dict, params: dict | None, trend: dict | None = None,
                      unit: int = 1, trade: dict | None = None, bonds: bool = False,
                      housing: float = 0) -> tuple[dict, dict]:
    """Solve the free parameters that make the genesis plan an income-expenditure
    equilibrium, given the others:

    * transfers close the public budget, interest included, at the sourced balance,
    * depreciation makes planned private investment equal replacement plus trend growth,
    * the income propensity makes planned consumption what households choose at
      planned disposable income (all net profit is eventually distributed).

    This only sets initial conditions and constant behaviour. Nothing steers the
    economy back to the plan afterwards. Parameters passed explicitly are kept.
    """
    out = SolvedParameters(params or {})
    w = unit * ASSUMPTIONS["wage_cents_per_worker_quarter"][0]
    _, (_, pp, pf), import_unit = trade_technology(unit, t, trade)
    T = p["absorption_cents"]
    units = p["raw_output_units"] + p["part_output_units"] + p["final_output_units"]
    public_parts = max(1, round(0.17 * p["investment_part_units"]))
    home_parts = round(housing * p["investment_part_units"])
    private_parts = p["investment_part_units"] - public_parts - home_parts
    growth_rate = trend["productivity_bps"] / 10000 if trend else 0.0  # net investment keeps pace with output
    out.setdefault("capital_depreciation_per_quarter",
                   round(private_parts / (_free(out, "capacity_headroom") * units) - growth_rate, 4))
    wages = p["employment"] * w
    income_tax = round(0.325 * wages)  # 25% and 40% brackets on a two-earner household
    contributions = round(0.1 * wages)
    fees = unit_tax(unit, out) * units
    benefits = round((p["labour_force"] - p["employment"]) * w * _free(out, "benefit_replacement"))
    purchases = p["government_final_units"] * pf + public_parts * pp + p["public_workers"] * w
    deficit = round(-target_value(t, "government_balance_share") * T)
    annual = PERIODS_PER_YEAR * T
    coupons = round(annual * target_value(t, "government_debt_held_by_mfis_to_annual_output") * quarterly_rate_bps(bond_yield(unit)) / 10000)
    if bonds:
        coupons += round(other_public_debt(p, t) * quarterly_rate_bps(bond_yield(unit)) / 10000)
    transfers = income_tax + contributions + fees + deficit - purchases - benefits - coupons
    out.setdefault("social_transfer_share", round(min(1.0, max(0.0, transfers / income_tax)), 4))
    transfers = round(out["social_transfer_share"] * income_tax)
    replacement = out["capital_depreciation_per_quarter"] * _free(out, "capacity_headroom") * units * pp
    profit = (p["final_output_units"] * pf + p["investment_part_units"] * pp
              - p["private_workers"] * w - fees - replacement - import_unit * units)
    if trend and unit != 1:
        # On a growing path firms keep what extra cash, stock and plant cost, less what they
        # borrow on top, and banks keep what their capital must grow by. Owners get the rest.
        g = (trend["productivity_bps"] + trend["inflation_target_bps"]) / 10000
        q, prices, _ = trade_technology(unit, t, trade)
        base = w / q + unit_tax(unit, out) + import_unit
        cost = sum(o * (base + up) for o, up in zip(
            (p["raw_output_units"], p["part_output_units"], p["final_output_units"]), (0, *prices[:2]), strict=True))
        plant = growth_rate * _free(out, "capacity_headroom") * units * pp
        # Higher prices do not make a given stock cost cash: units leave at today's price too.
        profit -= (g * CASH_QUARTERS + growth_rate * STOCK_QUARTERS) * cost + plant - g * annual * target_value(t, "nfc_debt_to_annual_output")
        bank_retained = g * annual * target_value(t, "bank_capital_to_annual_output")
    else:
        bank_retained = 0
    # Net interest that banks receive from the public sector and pass on; loan interest is
    # already inside firm profit.
    public_interest = coupons + annual * target_value(t, "bank_reserves_to_annual_output") * quarterly_rate_bps(
        target_value(t, "policy_rate_deposit_facility")) / 10000 - bank_retained
    disposable = wages - income_tax - contributions + benefits + transfers + profit + public_interest
    wealth = round(household_money_share(p, t, out, unit, trade)
                   * target_value(t, "broad_money_to_annual_output") * PERIODS_PER_YEAR * T)
    from_wealth = wealth * _free(out, "mpc_wealth_mid_bps") // 10000
    out.setdefault("mpc_income_mid_bps",
                   min(10000, round(10000 * (p["household_final_units"] * pf + home_parts * pp - from_wealth) / disposable)))
    budget = dict(disposable_income_cents=round(disposable), consumption_cents=p["household_final_units"] * pf + home_parts * pp, home_parts=home_parts,
                  transfers_cents=transfers, profit_cents=round(profit), investment_cents=private_parts * pp, planned_deficit_cents=deficit, bank_retained_cents=bank_retained,
                  public_spending_cents=purchases + benefits + transfers + coupons)
    return out, budget


def _free(params, name):
    default, lo, hi, _ = FREE_PARAMETERS[name]
    v = (params or {}).get(name, default)
    if not lo <= v <= hi and not isinstance(params, SolvedParameters):
        raise ValueError(f"{name}={v} outside declared bounds [{lo}, {hi}]")
    return v


def scenario(*, seed: int = 7, households: int = 1000, firms_per_sector: int = 5, steps: int = 40,
             consumption_rule: bool = True, targets: dict | None = None, params: dict | None = None,
             closure: bool | dict = False) -> Scenario:
    """Build the genesis scenario.

    ``closure=False`` reproduces the R-series genesis exactly. ``closure=True`` starts
    the economy at rest under its own rules and enables ``CLOSURE_RULES``; a dict
    overrides single rules (None removes one).
    """
    t = load_targets() if targets is None else targets
    unknown = set(params or {}) - set(FREE_PARAMETERS)
    if unknown:
        raise ValueError(f"unknown free parameters {sorted(unknown)}")
    # One model cent is 1/100 of an R-series cent in the closed genesis: quarterly trend
    # inflation of 0.5% on a price of 170 whole cents would always round to zero.
    unit = 1 if closure is False else 100
    trade = None if closure is False else dict(CLOSURE_RULES, **(closure if isinstance(closure, dict) else {})).get("trade")
    p = plan(households, t, unit, trade)
    options = {} if closure is False else dict(CLOSURE_RULES, **(closure if isinstance(closure, dict) else {}))
    housing = options.get("housing_share") or 0
    bonds_on = closure is not False and bool(dict(CLOSURE_RULES, **(closure if isinstance(closure, dict) else {})).get("household_bonds"))
    solved = budget = None
    if closure is not False:
        for name in params or {}:
            _free(params, name)  # caller-supplied values stay inside their bounds
        trend = dict(CLOSURE_RULES, **(closure if isinstance(closure, dict) else {})).get("trend")
        solved, budget = closed_parameters(p, t, params, trend, unit, trade, bonds_on, housing)
        params = solved
    real, nominal = (lambda k: 1.0), (lambda k: 1.0)
    if closure is not False and trend:
        # Announced public plans follow trend: volumes with productivity, wages and benefits
        # with productivity and the inflation target.
        a, b = trend["productivity_bps"], trend["inflation_target_bps"]
        def real(k):
            return growth(a, k) / 10**9
        def nominal(k):
            return growth(a + b, k) / 10**9
    template = Path(str(resources.files("civitas"))).parents[1] / "scenarios" / "integrated_two_bank_cross_credit_v1.json"
    base = Scenario.from_file(template)
    nf = 3 * firms_per_sector
    q, prices, import_unit = trade_technology(unit, t, trade)
    w = unit * ASSUMPTIONS["wage_cents_per_worker_quarter"][0]
    head = _free(params, "capacity_headroom")
    outputs = (p["raw_output_units"], p["part_output_units"], p["final_output_units"])
    per_firm = [math.ceil(head * o / firms_per_sector) for o in outputs]
    cpu = ASSUMPTIONS["capital_output_per_unit"][0]
    capital_by_sector = [math.ceil(x / cpu) for x in per_firm]
    annual = PERIODS_PER_YEAR * p["absorption_cents"]
    broad = round(target_value(t, "broad_money_to_annual_output") * annual)
    hh_share = household_money_share(p, t, params, unit, trade)
    held = other_public_debt(p, t) if bonds_on else 0
    wealth = wealth_vector(seed, households, round(hh_share * broad + held), target_value(t, "household_wealth_gini"))
    holdings = {}
    if held:
        # The richest fifth stands in for the other holders; bonds are part of their wealth.
        top = sorted(range(households), key=lambda h: (-wealth[h], h))[:max(1, households // 5)]
        weight = sum(wealth[h] for h in top)
        holdings = {h: round(held * wealth[h] / weight) for h in top}
        wealth = [x - holdings.get(h, 0) for h, x in enumerate(wealth)]
    firm_cash = round((1 - hh_share) * broad / nf)
    # Bank capital (sourced MFI capital/GDP) is paid in at genesis by the richest
    # households, split equally. Their opening wealth is topped up by that amount,
    # so the subscription converts deposits into bank equity without failing.
    bank_capital = round(target_value(t, "bank_capital_to_annual_output") * annual)
    household_target = list(wealth)  # target deposits, before bank subscriptions
    owner_count = max(10, households // 10)
    share = -(-bank_capital // owner_count) + 1
    banks = 2  # the template's deposit_bank_count; owners are chosen per bank group
    for i in range(banks):
        n = owner_count // banks + int(i < owner_count % banks)
        for h in sorted(range(i, households, banks), key=lambda j: (-wealth[j], j))[:n]:
            wealth[h] += share

    sectors = [replace(sec, price_cents=prices[i], wage_cents=w, productivity=q,
                       demand_probability=(0.0, 0.0, 1.0)[i], resource_per_unit=1)
               for i, sec in enumerate(base.sectors)]
    network = {"schema_version": 1, "recipes": [
        {"output": "raw", "capacity_units": per_firm[0], "inputs": []},
        {"output": "part", "capacity_units": per_firm[1], "inputs": [{"commodity": "raw", "numerator": 1, "denominator": 1}]},
        {"output": "final", "capacity_units": per_firm[2], "inputs": [{"commodity": "part", "numerator": 1, "denominator": 1}]}]}
    g_units, i_pub = p["government_final_units"], max(1, round(0.17 * p["investment_part_units"]))
    orders, payroll = [], []
    for step in range(steps):
        gu, iu, gw = round(g_units * real(step)), round(i_pub * real(step)), round(w * nominal(step))
        money = 2 * nominal(step) / real(step)
        orders.append(dict(step=step, sector=2, units=gu, budget_cents=round(gu * prices[2] * money), purpose="consumption"))
        orders.append(dict(step=step, sector=1, units=iu, budget_cents=round(iu * prices[1] * money), purpose="investment"))
        payroll.append(dict(step=step, max_workers=p["public_workers"], wage_cents=gw, budget_cents=p["public_workers"] * gw))
    tax = dict(step=0, brackets=[dict(lower_cents=0, rate_bps=2500), dict(lower_cents=w, rate_bps=4000)],
               social_contribution_bps=1000, benefit_per_worker_cents=round(w * _free(params, "benefit_replacement")),
               benefit_budget_cents=p["labour_force"] * w)
    # Brackets and benefits are indexed once a year.
    taxes = [tax] + ([dict(tax, step=k, brackets=[dict(r, lower_cents=round(r["lower_cents"] * nominal(k))) for r in tax["brackets"]],
                           benefit_per_worker_cents=round(tax["benefit_per_worker_cents"] * nominal(k)),
                           benefit_budget_cents=round(tax["benefit_budget_cents"] * nominal(k)))
                      for k in range(4, steps, 4)] if nominal(1) != 1.0 else [])
    # Bond proceeds settle at the central bank; a sweep settles after that period's
    # purchases and funds the following quarter. Quarter 1 receives one quarter of
    # planned spending from the genesis issue as working cash, then each quarter
    # the deficit issue's proceeds.
    planned_spending = (g_units * prices[2] + i_pub * prices[1] + p["public_workers"] * w
                        + round((p["labour_force"] - p["employment"]) * w * _free(params, "benefit_replacement")))
    # Sovereign term bonds. CIVITAS coupons are one payment at maturity, so the term
    # coupon is the per-quarter yield times the term (assumption: 3.75% a year,
    # between the 2.75% policy rate and the 4.2% ten-year yield). The engine bounds
    # a term coupon at 10000 bps, so every bond runs 10000 // yield quarters (108 at
    # 3.75%); horizons beyond that would need rollover auctions.
    # Only the MFI-held part of the debt (sourced, 31.2% of GDP) is issued at
    # genesis, because banks are the only modelled bond holders; the rest (other
    # financial corporations, households, rest of the world) is not represented.
    # Each later quarter the Treasury issues new bonds equal to the sourced deficit
    # (3.2% of output) and moves those proceeds to its commercial account.
    per_quarter = quarterly_rate_bps(bond_yield(unit))
    term = 10000 // per_quarter
    coupon = per_quarter * term
    mfi = target_value(t, "government_debt_held_by_mfis_to_annual_output")
    opening_face = round(mfi * annual)
    deficit_face = round(-target_value(t, "government_balance_share") * p["absorption_cents"])

    def auction(step, face):
        return dict(kind="omo_auction", step=step, currency="CIV", face=face, maturity=step + term,
                    max_coupon_bps=coupon,
                    bids=[dict(bank_index=b, face=face // 2 + (face % 2 if b == 0 else 0), coupon_bps=coupon)
                          for b in range(2)])
    requests = [auction(0, opening_face)] + [auction(k, deficit_face) for k in range(1, steps)]
    market = dict(max_face_minor=opening_face + deficit_face * steps, min_price_bps=8000, max_price_bps=12000,
                  requests=requests)
    sweeps = [dict(step=1, kind="treasury_sweep_out", cents=min(planned_spending, opening_face))] + [
        dict(step=k, kind="treasury_sweep_out", cents=deficit_face) for k in range(2, steps)]
    rules = None
    opening_cash = {}
    policy_rate = quarterly_rate_bps(target_value(t, "policy_rate_deposit_facility"))
    monetary = {}
    entry = {}
    if closure is not False:
        # The Treasury opens with one quarter of planned spending, restores that balance
        # each quarter from its own issue proceeds, and sells new bonds to keep its account
        # at the central bank at the opening level. That account is large (the whole genesis
        # issue): the past spending it paid for is not modelled, and drawing it down instead
        # would push extra reserves into banks. The genesis issue is
        # the sourced MFI-held debt stock. Offers are generous so that need, not the
        # schedule, sets issuance; unsold offers create neither debt nor money.
        spending = budget["public_spending_cents"]
        offer = round(0.15 * p["absorption_cents"] * nominal(steps))
        # Staggered maturities up to five years, each repaid with its coupon and rolled over by
        # need. (The R-series bond paid its whole coupon after 27 years, so banks earned none.)
        life, bonds = 20, 0

        def issue(step, face, quarters):
            row = auction(step, face)
            rate = per_quarter * quarters
            return dict(row, maturity=step + quarters, max_coupon_bps=rate, bids=[dict(b, coupon_bps=rate) for b in row["bids"]])
        parts = [opening_face // life + (i < opening_face % life) for i in range(life)]
        # Each holder of the other public debt owns one five-year discount bond and buys a new
        # one, larger by trend growth, when it matures.
        savers = []
        if holdings:
            for i, (h, face) in enumerate(holdings.items()):
                due, step = i % life + 1, 0
                while step < steps and face:
                    price = max(1, 10000 - per_quarter * (due - step))
                    size = round(face * nominal(step))
                    savers.append(dict(step=step, kind="omo_household_issue", buyer=h, face=size, maturity=due, price_bps=price))
                    if step == 0:
                        wealth[h] += size * price // 10000 + 1
                        bonds += size * price // 10000
                    step, due = due, due + life
            savers.sort(key=lambda r: r["step"])
        market.update(requests=savers + [issue(0, x, i + 1) for i, x in enumerate(parts)]
                      + [issue(k, offer, life) for k in range(1, steps)],
                      max_face_minor=4 * (opening_face + bonds) + offer * steps, treasury_ceiling_minor=opening_face + bonds)
        sweeps = [dict(step=k, kind="treasury_sweep_out", target_cents=round(spending * nominal(k))) for k in range(1, steps)]
        # The same opening firm deposits as before, shared by planned quarterly cost
        # instead of equally: a final-goods firm pays for parts as well as labour.
        fee = unit_tax(unit, params)
        cost = [o * (w / q + fee + import_unit + up) for o, up in zip(outputs, (0, *prices[:2]), strict=True)]
        working = [round(firm_cash * 3 * x / sum(cost)) for x in cost]
        rules = dict(schema_version=1, opening_treasury_cents=spending, **CLOSURE_RULES)
        for name in ("foreign_shocks", "accidents"):
            if isinstance(closure, dict) and closure.get(name):
                rules[name] = dict(rules[name], **closure[name])
        # Opening company debt (sourced stock), spread like the assets it finances (cash, stock at cost, plant), so
        # that no sector opens far more indebted than the others. With it
        # the sourced balance sheet closes: reserves + loans + bonds held by banks are about
        # equal to deposits + bank capital, so opening money is mostly bank credit, not reserves.
        debt = target_value(t, "nfc_debt_to_annual_output") * annual / firms_per_sector
        assets = [x + STOCK_QUARTERS * y / firms_per_sector + k * prices[1]
                  for x, o, y, k in zip(working, outputs, cost, capital_by_sector, strict=True)]
        loans = [round(debt * x / sum(assets)) for x in assets]
        own = [max(0, x - n) for x, n in zip(working, loans, strict=True)]
        passed_on = firms_per_sector * sum(n + o - x for x, n, o in zip(working, loans, own, strict=True))
        # Households receive their target deposits in part through that credit.
        base_total, receipts = sum(household_target), []
        reached = 0
        for x in household_target:
            before = passed_on * reached // base_total
            reached += x
            receipts.append(passed_on * reached // base_total - before)
        wealth = [x - r for x, r in zip(wealth, receipts, strict=True)]
        opening_cash = dict(opening_firm_cash_cents=own)
        if rules.get("accidents"):
            rules["accidents"] = dict(rules["accidents"], assets_cents_by_sector=[round(x) for x in assets])
        rules["opening_credit"] = dict(loan_cents_by_sector=loans, firm_cash_cents_by_sector=working,
                                       household_receipts_cents=receipts)
        if rules.pop("staggered_loans", None) and trend:
            # New loans that keep the sourced debt stock on trend, as a share of planned investment.
            rows, multiple = loan_ages(LOAN_TERM, (trend["productivity_bps"] + trend["inflation_target_bps"]) / 10000)
            rules["opening_credit"]["tranches"] = rows
            if rules.get("investment_finance"):
                rules["investment_finance"] = dict(rules["investment_finance"], debt_share_bps=min(10000, round(
                    10000 * debt * firms_per_sector / multiple / budget["investment_cents"])))
        # Rest point of the payout rule: normal liquidity is the opening deposit stock.
        # At rest both payout rules distribute exactly the planned net profit.
        interest = firms_per_sector * sum(loans) * ASSUMPTIONS["loan_rate_bps_per_quarter"][0] / 10000
        service = firms_per_sector * sum(loans) / 80 + interest
        net_profit = max(0, budget["profit_cents"] - interest)
        rules["payout"] = dict(rules["payout"], liquidity_quarters_bps=max(0, round(10000 * (
            firms_per_sector * sum(working) - net_profit * 10000 / rules["payout"]["excess_payout_bps"]) / (sum(cost) + service))))
        reserves = target_value(t, "bank_reserves_to_annual_output") * annual
        bank_profit = interest + opening_face * per_quarter / 10000 + reserves * policy_rate / 10000
        rules["bank_payout"] = dict(rules["bank_payout"], capital_target_bps=max(0, round(10000 * (
            bank_capital - (bank_profit - budget["bank_retained_cents"]) * 10000 / rules["bank_payout"]["excess_payout_bps"]) / (debt * firms_per_sector + opening_face))))
        expected = round(net_profit + bank_profit - budget["bank_retained_cents"])
        share = rules.get("owner_wealth_share_bps", 10000)
        rich = sorted(range(households), key=lambda h: (-wealth[h], h))[:max(1, -(-households * share // 10000))]
        # Who receives planned income and holds wealth matters once thrift differs: solve the
        # income propensity again so that planned total consumption is still what households choose.
        if rules.get("thrift_by_wealth"):
            yields = {h: x * per_quarter / 10000 for h, x in holdings.items()}
            labour = budget["disposable_income_cents"] - expected - sum(yields.values())
            order = sorted(range(households), key=lambda h: (-wealth[h], h))
            half_y, half_w = THRIFT_SPREAD_BPS
            mw = _free(params, "mpc_wealth_mid_bps")
            def spending(mid):
                total = 0.0
                # the same bounds as the behaviour itself: propensities spread evenly below a cap of one
                bottom, top_y = max(0, mid - half_y), min(10000, mid + half_y)
                for i, h in enumerate(order):
                    x = 2 * (i + 0.5) / households - 1
                    income = labour / households + (expected / len(rich) if i < len(rich) else 0) + yields.get(h, 0)
                    total += (bottom + (top_y - bottom) * (x + 1) / 2) * income + max(0, mw + half_w * x) * household_target[h]
                return total / 10000
            low, high = 0, 10000 + half_y
            while high - low > 1:
                middle = (low + high) // 2
                low, high = (middle, high) if spending(middle) < budget["consumption_cents"] else (low, middle)
            params["mpc_income_mid_bps"] = high + THRIFT_CORRECTION_BPS
        rules["opening_dividends_cents"] = [0] * households
        for i, h in enumerate(rich):
            rules["opening_dividends_cents"][h] = expected // len(rich) + (i < expected % len(rich))
        # Shares of each sector's output that end up with consumers and private investors.
        home = budget["home_parts"]
        c_units, i_units = p["household_final_units"], p["investment_part_units"] - i_pub - home
        rules["survey"] = dict(
            consumption_bps_by_sector=[round(10000 * (c_units + (home if k < 2 else 0)) / o) for k, o in enumerate(outputs)],
            investment_bps_by_sector=[round(10000 * i_units / o) for o in outputs[:2]] + [0])
        rules.pop("trade", None)
        rules.pop("household_bonds", None)
        rules.pop("housing_share", None)
        if rules.get("debt_rule"):
            rules["debt_rule"] = dict(rules["debt_rule"], annual_output_cents=annual,
                                      reference_bps=round(10000 * -target_value(t, "government_balance_share") * 2500
                                                          / (trend["productivity_bps"] + trend["inflation_target_bps"])) if trend
                                      else round(10000 * (opening_face + held) / annual))
        shocks = rules.pop("foreign_shocks", None)
        if trade:
            exports = p["export_final_units"] * prices[2]
            energy = round(import_unit * trade["energy_share"] / trade["import_share"])
            rules["foreign"] = dict(
                opening_cents=round(trade["opening_quarters"] * exports), energy_cents_per_unit=energy,
                other_cents_per_unit=import_unit - energy, export_budget_cents=exports, **shocks)
            rules["survey"]["foreign_bps_by_sector"] = [round(10000 * p["export_final_units"] / o) for o in outputs]
        for name, value in (closure if isinstance(closure, dict) else {}).items():
            if name in ("trade", "foreign_shocks", "accidents", "household_bonds", "housing_share", "debt_rule") and value:
                continue  # used above
            if value is None:
                rules.pop(name, None)
            else:
                rules[name] = value
    if closure is not False and rules.pop("monetary_rule", None):
        # Taylor rule around the current policy rate: 1.5 on inflation (yearly average, 2% target)
        # and 0.5 a year on the output gap. Loans are priced at the policy rate plus a margin that
        # reproduces the assumed lending rate at genesis.
        margin = ASSUMPTIONS["loan_rate_bps_per_quarter"][0] - policy_rate
        monetary = dict(
            central_bank_rule=dict(mode="feedback", floor_bps=0, cap_bps=400,
                                   inflation_target_bps=trend["inflation_target_bps"] if trend else 0,
                                   output_target_minor=p["investment_part_units"] * prices[1]
                                   + p["final_output_units"] * prices[2],
                                   **MONETARY_RULE),
            market_rate_policy=dict(reserve_target_bps=1000, liquidity_premium_bps=50, loss_premium_bps=40,
                                    markup_bps=2 * margin, cap_bps=1000),
            credit_interest_bps=0)
    if closure is not False and not monetary:
        rules.pop("credit_spread", None)  # no market lending rates without the Taylor-rule genesis
    if closure is not False and not rules.get("confidence"):
        rules.pop("survey", None)
    if closure is not False and not rules.get("disposable_income_budget"):
        rules.pop("opening_dividends_cents", None)
    if closure is not False and not rules.get("firm_entry"):
        rules.pop("entry_utilisation_bps", None)
    if closure is not False and rules.pop("firm_entry", None):
        # A vacant market slot can be filled by a new company, one per quarter, funded by the
        # richest households with the opening equity of an average firm. Without entry every
        # failure would remove capacity from its sector for good.
        plant = round(sum(capital_by_sector) / 3 * prices[1])
        entry = dict(firm_reentry_enabled=True, firm_entry_mode="incorporation_v1",
                     firm_reentry_contribution_cents=round(firm_cash + plant - debt / 3),
                     incorporation_owner_count=max(2, households // 20), incorporation_max_per_period=1)
    if closure is not False:
        # Fixed plant limits must not bind as output grows; installed capital does.
        for row in network["recipes"]:
            row["capacity_units"] *= 4
    behaviour = dict(schema_version=1, **opening_cash, initial_household_wealth_cents=wealth,
                     opening_capital_units=capital_by_sector, input_aware_hiring=False,
                     # At rest, firms hold the buffer their own planning rule asks for: STOCK_QUARTERS
                     # of sales (inventory_buffer_bps). The R-series used half a quarter.
                     opening_inventory_units=[math.ceil(o / firms_per_sector * (0.5 if closure is False else STOCK_QUARTERS)) for o in outputs],
                     planning_baseline_units=[0, p["investment_part_units"], p["final_output_units"]])
    if consumption_rule:
        mi, mw = _free(params, "mpc_income_mid_bps"), _free(params, "mpc_wealth_mid_bps")
        homes = round(10000 * budget["home_parts"] * prices[1] / budget["consumption_cents"]) if budget and housing else 0
        weights = [0, homes, 10000 - homes]
        width = THRIFT_SPREAD_BPS[0] if rules and rules.get("thrift_by_wealth") else 1400
        behaviour["consumption"] = dict(mpc_income_bps=[max(0, round(mi) - width), min(10000, round(mi) + width)],
                                        mpc_wealth_bps=[max(0, round(mw) - 175), min(10000, round(mw) + 175)],
                                        sector_weights_bps=weights, max_units_per_sector=50 if unit == 1 else 50 * GOODS_SPLIT,
                                        income_smoothing_bps=round(_free(params, "income_smoothing_bps")))
    # Rule parameters follow the M4/M6 qualification scenarios, rescaled to this unit system.
    qp = dict(markup_bps=[3000] * nf, stickiness_bps=[5000] * nf,
              inventory_target_units=[max(1, per_firm[f // firms_per_sector] // 4) for f in range(nf)],
              shortage_gain_bps=2500, inventory_gain_bps=1000 if closure is False else 3000,
              # with 50% stickiness: 15% of the gap to target price per quarter in the R-series;
              # a third when closed: 12.3% of euro-area consumer prices change each month (ECB WP 2669).
              # Slack moves prices three times as much as in the R-series, set after the first
              # interest-rate tests, in which inflation reacted too weakly.
              cost_pass_bps=3000 if closure is False else 6500, competition_bps=1000,
              max_change_bps=2000, cap_cents=prices[2] * 20)
    if closure is not False:
        # Opening quotes are the rest point of the cost-plus rule: markup_k = price_k / unit cost_k - 1,
        # and the stock that counts as normal in pricing equals the stock planning aims for.
        fee, upstream, markups = unit_tax(unit, params), 0, []
        for price in prices:
            markups += [max(0, round((price / (w / q + fee + import_unit + upstream) - 1) * 10000))] * firms_per_sector
            upstream = price
        qp.update(markup_bps=markups, inventory_target_units=[
            max(1, math.ceil(STOCK_QUARTERS * outputs[f // firms_per_sector] / firms_per_sector)) for f in range(nf)])
    wp = dict(floor_cents=w // 2, cap_cents=w * 4, reservation_cents=w // 2, reservation_skill_bps=1000,
              vacancy_gain_bps=2000, unemployment_gain_bps=round(_free(params, "wage_unemployment_gain_bps")), indexation_bps=5000 if closure is False else 2500, max_change_bps=2000,  # inflation has a formal role in pay for about a fifth of euro-area employees (ECB Bulletin 7/2021)
              downward_rigidity_bps=5000)
    bc = dict(schema_version=1, expectation_gain_bps=[2500 if closure is not False else 5000 if f % 2 == 0 else 8000 for f in range(nf)],
              inventory_buffer_bps=[10000 if closure is False else round(10000 * STOCK_QUARTERS)] * nf,
              max_new_workers=[max(20, math.ceil(per_firm[f // firms_per_sector] / q)) for f in range(nf)],
              investment_lag_periods=2, forecast_cap_units=max(per_firm) * 4)
    return replace(base, name="euro_area_genesis_v1", seed=seed, steps=steps, population=p["labour_force"],
                   household_size=ASSUMPTIONS["household_size"][0], firms_per_sector=firms_per_sector,
                   labor_participation=1, sectors=sectors, production_network=network,
                   initial_household_cash_cents=0, initial_firm_cash_cents=firm_cash,
                   initial_capital_units_per_firm=max(capital_by_sector), capital_output_per_unit=cpu,
                   capital_target_buffer=round(head - 1, 4),
                   capital_depreciation_rate=_free(params, "capital_depreciation_per_quarter"),
                   banking=dict(base.banking, initial_capital_cents=bank_capital, owner_count=owner_count,
                                capital_bps=ASSUMPTIONS["bank_capital_ratio_bps"][0],
                                reserve_bps=ASSUMPTIONS["bank_reserve_ratio_bps"][0]),
                   credit_max_principal_per_firm_cents=round(2 * annual / nf), 
                   # A loan is repaid in equal instalments over its term; this caps the share of cash a
                   # firm spends on debt service. 80 quarters stand for loans that are mostly rolled over.
                   credit_repayment_fraction=0.025 if closure is False else 0.25,
                   redistribution_share=_free(params, "social_transfer_share"),
                   transfer_recipient_fraction=ASSUMPTIONS["transfer_recipients"][0],
                   initial_resource=10**15, resource_capacity=10**15, regeneration_rate=0,
                   **dict(dict(credit_interest_bps=ASSUMPTIONS["loan_rate_bps_per_quarter"][0]), **monetary), credit_term_periods=40 if closure is False else LOAN_TERM,
                   resource_extraction_fee_cents_per_unit=unit_tax(unit, params),
                   **({} if closure is False or not rules.get("orderly_liquidation") else dict(salvage_max_units_per_buyer=10**9, salvage_price_bps=SALVAGE_BPS)),
                   central_bank_enabled=True,
                   central_bank_rate_bps=quarterly_rate_bps(target_value(t, "policy_rate_deposit_facility")),
                   central_bank_operations=sweeps, open_market_policy=market, dividend_share=_free(params, "dividend_share"),
                   public_budget=dict(schema_version=1, orders=orders, payroll=payroll),
                   tax_policy=dict(schema_version=1, schedule=taxes),
                   fiscal_monetary_regime=dict(schema_version=1, mode="independent_market_finance",
                                               primary_financing="market_only", facilities_permitted=False),
                   quote_policy=qp, wage_policy=wp,
                   price_indices=dict(consumer_basket_units=[0, 0, 1], producer_basket_units=[1, 1, 1]),
                   expectation_policy=dict(mode="adaptive", initial_bps=0, gain_bps=5000, cap_bps=3000,
                                           substitution_pairs=[], cost_expectation_bps=1000),
                   business_cycle_policy=bc, capital_investment_budget_share=0.3,
                   investment_policy=dict(min_sales_bps=0, max_credit_rate_bps=10000, require_operating_surplus=False),
                   **entry, macro_behaviour_policy=behaviour, macro_closure_policy=rules, household_savings_rate=ASSUMPTIONS["legacy_savings_rate"][0])
