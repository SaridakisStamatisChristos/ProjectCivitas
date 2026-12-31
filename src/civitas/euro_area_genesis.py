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


def plan(households: int, targets: dict | None = None) -> dict:
    """Solve genesis-planned quarterly flows from targets and assumptions."""
    t = load_targets() if targets is None else targets
    labour = households * ASSUMPTIONS["household_size"][0]
    employment = round(labour * (1 - target_value(t, "unemployment_rate")))
    cs, gs, is_ = (target_value(t, k) for k in ("consumption_share_of_absorption",
                                                "government_consumption_share_of_absorption",
                                                "investment_share_of_absorption"))
    q = ASSUMPTIONS["productivity_units_per_worker"][0]
    w = ASSUMPTIONS["wage_cents_per_worker_quarter"][0]
    pr, pp, pf = ASSUMPTIONS["prices_cents"][0]
    pub = ASSUMPTIONS["public_wage_share_of_government_consumption"][0]
    # Per unit of absorption T: x final for households, g final for government,
    # k parts for investment, public workers; total employment equals target.
    x, g, k, public = cs / pf, gs * (1 - pub) / pf, is_ / pp, gs * pub / w
    per_t = (3 * (x + g) + 2 * k) / q + public
    T = employment / per_t
    out = dict(labour_force=labour, employment=employment, absorption_cents=round(T),
               household_final_units=round(x * T), government_final_units=round(g * T),
               investment_part_units=round(k * T), public_workers=round(public * T))
    out["final_output_units"] = out["household_final_units"] + out["government_final_units"]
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


CLOSURE_RULES = {
    # Declared behaviour of the closed genesis (``closure=True``). None of these is
    # sourced; each is a round-number assumption, separately removable by passing
    # ``closure={"rule": None}``.
    "disposable_income_budget": True,
    "opening_investment_plan": True,
    "unfilled_orders_signal": True,
    "public_goods_priority": True,
    "stock_adjustment_bps": 2500,
    "wage_slack": {"normal_unemployment_bps": 650},  # the sourced unemployment rate
    "payout": {"liquidity_quarters_bps": 20000, "excess_payout_bps": 1250},
    "investment_finance": {"debt_share_bps": 5000, "user_cost_elasticity_bps": 5000,
                           "reference_rate_bps": 110},
}


class SolvedParameters(dict):
    """Parameters solved from the plan; calibration bounds do not apply to them."""


def closed_parameters(p: dict, t: dict, params: dict | None) -> tuple[dict, dict]:
    """Solve the free parameters that make the genesis plan an income-expenditure
    equilibrium, given the others:

    * transfers close the public budget at the sourced balance,
    * depreciation makes planned private investment equal replacement,
    * the income propensity makes planned consumption what households choose at
      planned disposable income (all net profit is eventually distributed).

    This only sets initial conditions and constant behaviour. Nothing steers the
    economy back to the plan afterwards. Parameters passed explicitly are kept.
    """
    out = SolvedParameters(params or {})
    w = ASSUMPTIONS["wage_cents_per_worker_quarter"][0]
    _, pp, pf = ASSUMPTIONS["prices_cents"][0]
    T = p["absorption_cents"]
    units = p["raw_output_units"] + p["part_output_units"] + p["final_output_units"]
    public_parts = max(1, round(0.17 * p["investment_part_units"]))
    private_parts = p["investment_part_units"] - public_parts
    out.setdefault("capital_depreciation_per_quarter",
                   round(private_parts / (_free(out, "capacity_headroom") * units), 4))
    wages = p["employment"] * w
    income_tax = round(0.325 * wages)  # 25% and 40% brackets on a two-earner household
    contributions = round(0.1 * wages)
    fees = round(_free(out, "indirect_tax_cents_per_unit")) * units
    benefits = round((p["labour_force"] - p["employment"]) * w * _free(out, "benefit_replacement"))
    purchases = p["government_final_units"] * pf + public_parts * pp + p["public_workers"] * w
    deficit = round(-target_value(t, "government_balance_share") * T)
    transfers = income_tax + contributions + fees + deficit - purchases - benefits
    out.setdefault("social_transfer_share", round(min(1.0, max(0.0, transfers / income_tax)), 4))
    transfers = round(out["social_transfer_share"] * income_tax)
    profit = ((p["household_final_units"] + p["government_final_units"]) * pf + p["investment_part_units"] * pp
              - p["private_workers"] * w - fees - private_parts * pp)
    disposable = wages - income_tax - contributions + benefits + transfers + profit
    wealth = round(ASSUMPTIONS["household_share_of_broad_money"][0]
                   * target_value(t, "broad_money_to_annual_output") * PERIODS_PER_YEAR * T)
    from_wealth = wealth * _free(out, "mpc_wealth_mid_bps") // 10000
    out.setdefault("mpc_income_mid_bps",
                   min(10000, round(10000 * (p["household_final_units"] * pf - from_wealth) / disposable)))
    budget = dict(disposable_income_cents=disposable, consumption_cents=p["household_final_units"] * pf,
                  transfers_cents=transfers, profit_cents=profit, planned_deficit_cents=deficit,
                  public_spending_cents=purchases + benefits + transfers)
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
    p = plan(households, t)
    solved = budget = None
    if closure is not False:
        for name in params or {}:
            _free(params, name)  # caller-supplied values stay inside their bounds
        solved, budget = closed_parameters(p, t, params)
        params = solved
    template = Path(str(resources.files("civitas"))).parents[1] / "scenarios" / "integrated_two_bank_cross_credit_v1.json"
    base = Scenario.from_file(template)
    nf = 3 * firms_per_sector
    q = ASSUMPTIONS["productivity_units_per_worker"][0]
    w = ASSUMPTIONS["wage_cents_per_worker_quarter"][0]
    prices = ASSUMPTIONS["prices_cents"][0]
    head = _free(params, "capacity_headroom")
    outputs = (p["raw_output_units"], p["part_output_units"], p["final_output_units"])
    per_firm = [math.ceil(head * o / firms_per_sector) for o in outputs]
    cpu = ASSUMPTIONS["capital_output_per_unit"][0]
    capital_by_sector = [math.ceil(x / cpu) for x in per_firm]
    annual = PERIODS_PER_YEAR * p["absorption_cents"]
    broad = round(target_value(t, "broad_money_to_annual_output") * annual)
    hh_share = ASSUMPTIONS["household_share_of_broad_money"][0]
    wealth = wealth_vector(seed, households, round(hh_share * broad), target_value(t, "household_wealth_gini"))
    firm_cash = round((1 - hh_share) * broad / nf)
    # Bank capital (sourced MFI capital/GDP) is paid in at genesis by the richest
    # households, split equally. Their opening wealth is topped up by that amount,
    # so the subscription converts deposits into bank equity without failing.
    bank_capital = round(target_value(t, "bank_capital_to_annual_output") * annual)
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
        orders.append(dict(step=step, sector=2, units=g_units, budget_cents=g_units * prices[2] * 2, purpose="consumption"))
        orders.append(dict(step=step, sector=1, units=i_pub, budget_cents=i_pub * prices[1] * 2, purpose="investment"))
        payroll.append(dict(step=step, max_workers=p["public_workers"], wage_cents=w, budget_cents=p["public_workers"] * w))
    tax = dict(step=0, brackets=[dict(lower_cents=0, rate_bps=2500), dict(lower_cents=w, rate_bps=4000)],
               social_contribution_bps=1000, benefit_per_worker_cents=round(w * _free(params, "benefit_replacement")),
               benefit_budget_cents=p["labour_force"] * w)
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
    per_quarter = quarterly_rate_bps(0.0375)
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
    if closure is not False:
        # The Treasury opens with one quarter of planned spending, restores that balance
        # each quarter from its own issue proceeds, and sells new bonds only when its
        # account at the central bank falls below the same amount. The genesis issue is
        # the sourced MFI-held debt stock. Offers are generous so that need, not the
        # schedule, sets issuance; unsold offers create neither debt nor money.
        spending = budget["public_spending_cents"]
        offer = round(0.15 * p["absorption_cents"])
        market.update(requests=[auction(0, opening_face)] + [auction(k, offer) for k in range(1, steps)],
                      max_face_minor=opening_face + offer * steps, treasury_ceiling_minor=spending)
        sweeps = [dict(step=k, kind="treasury_sweep_out", target_cents=spending) for k in range(1, steps)]
        # The same opening firm deposits as before, shared by planned quarterly cost
        # instead of equally: a final-goods firm pays for parts as well as labour.
        fee = round(_free(params, "indirect_tax_cents_per_unit"))
        cost = [o * (w / q + fee + up) for o, up in zip(outputs, (0, *prices[:2]), strict=True)]
        opening_cash = dict(opening_firm_cash_cents=[round(firm_cash * 3 * x / sum(cost)) for x in cost])
        rules = dict(schema_version=1, opening_treasury_cents=spending, **CLOSURE_RULES)
        for name, value in (closure if isinstance(closure, dict) else {}).items():
            if value is None:
                rules.pop(name, None)
            else:
                rules[name] = value
    behaviour = dict(schema_version=1, **opening_cash, initial_household_wealth_cents=wealth,
                     opening_capital_units=capital_by_sector, input_aware_hiring=False,
                     # At rest, firms hold the buffer their own planning rule asks for: one
                     # quarter of sales (inventory_buffer_bps 10000). The R-series used half.
                     opening_inventory_units=[math.ceil(o / firms_per_sector / (2 if closure is False else 1)) for o in outputs],
                     planning_baseline_units=[0, p["investment_part_units"], p["final_output_units"]])
    if consumption_rule:
        mi, mw = _free(params, "mpc_income_mid_bps"), _free(params, "mpc_wealth_mid_bps")
        behaviour["consumption"] = dict(mpc_income_bps=[max(0, round(mi) - 1400), min(10000, round(mi) + 1400)],
                                        mpc_wealth_bps=[max(0, round(mw) - 175), min(10000, round(mw) + 175)],
                                        sector_weights_bps=[0, 0, 10000], max_units_per_sector=50,
                                        income_smoothing_bps=round(_free(params, "income_smoothing_bps")))
    # Rule parameters follow the M4/M6 qualification scenarios, rescaled to this unit system.
    qp = dict(markup_bps=[3000] * nf, stickiness_bps=[5000] * nf,
              inventory_target_units=[max(1, per_firm[f // firms_per_sector] // 4) for f in range(nf)],
              shortage_gain_bps=2500, inventory_gain_bps=1000, cost_pass_bps=3000, competition_bps=1000,
              max_change_bps=2000, cap_cents=prices[2] * 20)
    if closure is not False:
        # Opening quotes are the rest point of the cost-plus rule: markup_k = price_k / unit cost_k - 1,
        # and the stock that counts as normal in pricing equals the stock planning aims for.
        fee, upstream, markups = round(_free(params, "indirect_tax_cents_per_unit")), 0, []
        for price in prices:
            markups += [max(0, round((price / (w / q + fee + upstream) - 1) * 10000))] * firms_per_sector
            upstream = price
        qp.update(markup_bps=markups, inventory_target_units=[
            max(1, math.ceil(outputs[f // firms_per_sector] / firms_per_sector)) for f in range(nf)])
    wp = dict(floor_cents=w // 2, cap_cents=w * 4, reservation_cents=w // 2, reservation_skill_bps=1000,
              vacancy_gain_bps=2000, unemployment_gain_bps=round(_free(params, "wage_unemployment_gain_bps")), indexation_bps=5000, max_change_bps=2000,
              downward_rigidity_bps=5000)
    bc = dict(schema_version=1, expectation_gain_bps=[2500 if closure is not False else 5000 if f % 2 == 0 else 8000 for f in range(nf)],
              inventory_buffer_bps=[10000] * nf,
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
                   credit_max_principal_per_firm_cents=round(2 * annual / nf), credit_repayment_fraction=0.025,
                   redistribution_share=_free(params, "social_transfer_share"),
                   transfer_recipient_fraction=ASSUMPTIONS["transfer_recipients"][0],
                   initial_resource=10**15, resource_capacity=10**15, regeneration_rate=0,
                   credit_interest_bps=ASSUMPTIONS["loan_rate_bps_per_quarter"][0], credit_term_periods=40,
                   resource_extraction_fee_cents_per_unit=round(_free(params, "indirect_tax_cents_per_unit")),
                   central_bank_enabled=True,
                   central_bank_rate_bps=quarterly_rate_bps(target_value(t, "policy_rate_deposit_facility")),
                   central_bank_operations=sweeps, open_market_policy=market, dividend_share=_free(params, "dividend_share"),
                   public_budget=dict(schema_version=1, orders=orders, payroll=payroll),
                   tax_policy=dict(schema_version=1, schedule=[tax]),
                   fiscal_monetary_regime=dict(schema_version=1, mode="independent_market_finance",
                                               primary_financing="market_only", facilities_permitted=False),
                   quote_policy=qp, wage_policy=wp,
                   price_indices=dict(consumer_basket_units=[0, 0, 1], producer_basket_units=[1, 1, 1]),
                   expectation_policy=dict(mode="adaptive", initial_bps=0, gain_bps=5000, cap_bps=3000,
                                           substitution_pairs=[], cost_expectation_bps=1000),
                   business_cycle_policy=bc, capital_investment_budget_share=0.3,
                   investment_policy=dict(min_sales_bps=0, max_credit_rate_bps=10000, require_operating_surplus=False),
                   macro_behaviour_policy=behaviour, macro_closure_policy=rules, household_savings_rate=ASSUMPTIONS["legacy_savings_rate"][0])
