"""Income-expenditure closure rules (opt-in, ``macro_closure_policy`` schema 1).

The first euro-area genesis collapsed for reasons that were rule errors, not
economic outcomes. Each rule below repairs one of them and can be switched on
or off separately, so its effect can be measured by ablation:

``disposable_income_budget``  households budget from after-tax income plus the
    dividends received at the end of the previous period. (The original budget
    used gross wages and never saw a dividend.)
``stock_adjustment_bps``      firms close this share of the gap between actual
    and desired stock per period, instead of all of it at once.
``capital_adjustment_bps``    firms size capital to expected sales (not to output that
    also refills stock) and close this share of the capacity gap per period on top
    of replacement: installing plant takes time.
``opening_investment_plan``   before any lagged plan exists, investment uses the
    opening forecast instead of zero.
``unfilled_orders_signal``    affordable orders that could not be filled count as
    unmet demand for the whole producing sector: household, input and government
    orders. (Originally input and government shortages were invisible, and every
    household shortage was credited to the cheapest seller alone.)
``wage_slack``                {"normal_unemployment_bps"}: wages respond to
    unemployment relative to a normal rate, and public employees count as
    employed. (The original rule counted them as unemployed.)
``payout``                    {"liquidity_quarters_bps", "excess_payout_bps"}:
    firms pay out part of the cash held above a liquidity target, net of the
    debt service due over the same horizon. Book equity must stay nonnegative.
``public_goods_priority``     when goods are scarce, government orders keep a
    proportional share instead of queueing behind every household.
``investment_finance``        {"debt_share_bps", "user_cost_elasticity_bps",
    "reference_rate_bps", "depreciation_bps"}: part of external capital purchases is financed by
    new loans, and desired capital falls as the loan rate raises the user cost
    of capital.
``opening_credit``            {"loan_cents_by_sector", "firm_cash_cents_by_sector",
    "household_receipts_cents"}: in the first period every firm takes up its share
    of the opening loan stock through ordinary audited bank lending and passes on
    what exceeds its opening cash. The result is an economy that starts with company
    debt on bank balance sheets instead of one whose money is all backed by reserves.
``bank_payout``               {"capital_target_bps", "excess_payout_bps"}: banks pay
    their owners part of the book equity above a target share of loans and bonds.
    (Without it all bank profit is retained forever.)
``low_stock_raises_price``    stock below normal raises a quote as stock above normal
    lowers it. (Originally empty shelves had no effect unless a buyer was turned away.)
``fair_input_rationing``      scarce inputs are shared in proportion to orders. (Originally
    buyers were served by a rotation over all firms, which put the last firm of each
    sector at the back of the queue in most quarters until it failed.)
``entry_utilisation_bps``     a new firm enters only where last quarter's orders used at
    least this share of the sector's capacity.
``basket_units``              a household buys up to this many units per payment.
``no_prepayment``             firms pay interest and instalments when due but do not repay
    loans early. (Originally a fixed share of cash went to creditors every quarter, so
    company debt melted away and took household income with it.)
``split_input_orders``        a firm buys inputs from all sellers within the price band, in
    proportion to their stock. (Originally each buyer took everything from one supplier, so
    a supplier's income depended on which buyer it drew.)
``price_band_bps``            buyers treat quotes within this band above the cheapest
    stocked seller as equivalent and pick the seller with most stock. (Originally all
    buyers queued at the single cheapest firm, ties broken by firm number: identical
    neighbours sold nothing, cut output and laid off staff without any lack of demand.)
``trend``                     {"productivity_bps", "inflation_target_bps"} per period:
    labour productivity grows at a constant rate, wage and price setters expect the
    inflation target, wages share in productivity and index only surprises, and the per-unit tax and
    the normal stock used in pricing keep pace. Inflation itself is not imposed.
``opening_dividends_cents``   one amount per household: dividends of the period before
    genesis, seen only by the first consumption budget. No money moves.
``thrift_by_wealth``          households keep their constant, heterogeneous propensities,
    but the thriftiest are the richest at genesis (persistent differences in thrift),
    instead of propensities unrelated to wealth.
``owner_wealth_share_bps``    firm owners are drawn from the richest households, this share
    of all households, instead of from everyone.
``confidence``                {"persistence_bps", "consumption_sd_bps", "investment_sd_bps"}:
    one common AR(1) sentiment shock, a pure function of the scenario seed, scales
    household budgets and capital orders. It is the only aggregate shock; without it
    the economy settles close to its trend and has no business cycle to measure.
``survey``                    {"consumption_bps_by_sector", "investment_bps_by_sector"}: firms
    read the confidence survey published at the start of the quarter and adjust output to
    how it differs from the average mood already reflected in their sales forecast. The
    weights are the shares of each sector's sales that go to consumers and investors.
``debt_rule``                 {"reference_bps", "annual_output_cents", "yearly_correction_bps"}:
    social transfers are cut by this share of the public debt above the reference, as the
    former EU debt rule asked (one twentieth a year). Debt is compared with declared trend
    output, so a recession alone does not tighten policy.
``foreign``, ``credit_spread`` trade and outside shocks; see ``foreign.py``.
``opening_treasury_cents``    declared opening Treasury deposit. It is an initial
    condition, part of opening money; nothing is added after genesis.

No rule creates money, goods or demand after genesis, targets an outcome, or
prevents a collapse. All decisions use realised or posted information only.
Everything is exact integer arithmetic. ``audit`` replays the decisions from
executed transactions.
"""
from __future__ import annotations

from collections import Counter
from fractions import Fraction
from functools import lru_cache
from math import ceil, floor

from civitas.monetary_ledger import bounded

BPS = 10000
FLAGS = ("split_input_orders", "no_prepayment", "low_stock_raises_price", "fair_input_rationing", "thrift_by_wealth", "disposable_income_budget", "opening_investment_plan", "unfilled_orders_signal",
         "public_goods_priority")
GROUPS = {"wage_slack": {"normal_unemployment_bps": (0, BPS)},
          "payout": {"liquidity_quarters_bps": (0, 40 * BPS), "excess_payout_bps": (1, BPS), "min_equity_bps": (0, BPS - 1)},
          "investment_finance": {"debt_share_bps": (0, BPS), "user_cost_elasticity_bps": (0, 5 * BPS),
                                 "reference_rate_bps": (0, BPS), "depreciation_bps": (0, BPS)}}
OPENING = {"loan_cents_by_sector", "firm_cash_cents_by_sector", "household_receipts_cents"}
GROUPS["confidence"] = {"persistence_bps": (0, BPS - 1), "consumption_sd_bps": (0, BPS), "investment_sd_bps": (0, BPS)}
GROUPS["trend"] = {"productivity_bps": (0, 500), "inflation_target_bps": (0, 500)}
GROUPS["bank_payout"] = {"capital_target_bps": (0, BPS), "excess_payout_bps": (1, BPS)}
KEYS = {"schema_version", "debt_rule", "foreign", "credit_spread", "survey", "basket_units", "entry_utilisation_bps", "owner_wealth_share_bps", "opening_dividends_cents", "price_band_bps", "capital_adjustment_bps", "opening_credit", "stock_adjustment_bps", "opening_treasury_cents", *FLAGS, *GROUPS}


def get(c, key):
    """Value of a closure rule, or None when the rule (or the policy) is off."""
    return (getattr(c, "macro_closure_policy", None) or {}).get(key) or None


def validate(c) -> None:
    p = c.macro_closure_policy
    if p is None:
        return
    if type(p) is not dict or p.get("schema_version") != 1 or set(p) - KEYS:
        raise ValueError("macro_closure_policy schema_version 1 with known keys required")
    if c.integrated_macro_version != 1 or c.business_cycle_policy is None or c.public_budget is None:
        raise ValueError("macro closure requires the integrated business-cycle economy with a public budget")
    if c.demography is not None or c.governance is not None:
        raise ValueError("macro closure is not yet supported with demography or governance")
    for k in FLAGS:
        if k in p and type(p[k]) is not bool:
            raise ValueError(f"{k} must be a boolean")
    if "stock_adjustment_bps" in p:
        bounded(p["stock_adjustment_bps"], "stock adjustment", 1, BPS)
    if "capital_adjustment_bps" in p:
        bounded(p["capital_adjustment_bps"], "capital adjustment", 1, BPS)
    if "owner_wealth_share_bps" in p:
        bounded(p["owner_wealth_share_bps"], "owner share", 1, BPS)
        if (c.macro_behaviour_policy or {}).get("initial_household_wealth_cents") is None:
            raise ValueError("owner_wealth_share_bps requires an opening wealth distribution")
    if "entry_utilisation_bps" in p:
        bounded(p["entry_utilisation_bps"], "entry utilisation", 0, 2 * BPS)
        if not c.firm_reentry_enabled:
            raise ValueError("entry_utilisation_bps requires firm entry")
    from civitas.foreign import validate as validate_foreign
    validate_foreign(c)
    if "debt_rule" in p:
        r = p["debt_rule"]
        if type(r) is not dict or set(r) != {"reference_bps", "annual_output_cents", "yearly_correction_bps"} or c.open_market_policy is None:
            raise ValueError("debt_rule needs reference_bps, annual_output_cents, yearly_correction_bps and a bond market")
        bounded(r["reference_bps"], "debt reference", 0, 10 * BPS)
        bounded(r["annual_output_cents"], "annual output", 1)
        bounded(r["yearly_correction_bps"], "debt correction", 0, BPS)
    if "survey" in p:
        s = p["survey"]
        if type(s) is not dict or set(s) - {"foreign_bps_by_sector"} != {"consumption_bps_by_sector", "investment_bps_by_sector"} or any(
                type(v) is not list or len(v) != len(c.sectors) for v in s.values()):
            raise ValueError("survey needs consumption and investment weights for every sector")
        for v in s.values():
            for x in v:
                bounded(x, "survey weight", 0, BPS)
        if "confidence" not in p:
            raise ValueError("survey requires the confidence rule")
    if "basket_units" in p:
        bounded(p["basket_units"], "basket units", 1, 10000)
    if "price_band_bps" in p:
        bounded(p["price_band_bps"], "price band", 0, BPS)
        if c.restrict_household_sales or c.societies is not None or c.buyer_price_information != "full":
            raise ValueError("price_band_bps requires a common market with posted prices")
    if "opening_treasury_cents" in p:
        bounded(p["opening_treasury_cents"], "opening Treasury deposit", 0, 2**62)
    for name, fields in GROUPS.items():
        if name not in p:
            continue
        g = p[name]
        if type(g) is not dict or set(g) != set(fields):
            raise ValueError(f"{name} requires {sorted(fields)}")
        for k, (lo, hi) in fields.items():
            bounded(g[k], k, lo, hi)
    o = p.get("opening_credit")
    if o is not None:
        if type(o) is not dict or set(o) - {"tranches"} != OPENING or not c.credit_enabled or c.credit_interest_bps is None:
            raise ValueError("opening_credit requires complete terms and interest-bearing credit")
        for k in ("loan_cents_by_sector", "firm_cash_cents_by_sector"):
            if type(o[k]) is not list or len(o[k]) != len(c.sectors):
                raise ValueError("opening_credit needs one amount per firm for each sector")
        households = (c.population + c.household_size - 1) // c.household_size
        if type(o["household_receipts_cents"]) is not list or len(o["household_receipts_cents"]) != households:
            raise ValueError("opening_credit needs one receipt per household")
        for r in o.get("tranches", []):
            if type(r) is not dict or set(r) != {"term", "weight"}:
                raise ValueError("invalid opening loan tranche")
            bounded(r["term"], "opening loan term", 1, c.credit_term_periods)
            bounded(r["weight"], "opening loan weight", 1, 2**40)
        for k in sorted(OPENING):
            for x in o[k]:
                bounded(x, "opening credit amount", 0, 2**62)
        own = (c.macro_behaviour_policy or {}).get("opening_firm_cash_cents") or [c.initial_firm_cash_cents] * len(c.sectors)
        if any(a + b < x for a, b, x in zip(own, o["loan_cents_by_sector"], o["firm_cash_cents_by_sector"], strict=True)):
            raise ValueError("opening firm cash exceeds own funds plus opening loans")
        paid = sum(a + b - x for a, b, x in zip(own, o["loan_cents_by_sector"], o["firm_cash_cents_by_sector"], strict=True))
        if paid * c.firms_per_sector != sum(o["household_receipts_cents"]):
            raise ValueError("opening receipts must equal what firms pass on")
    d = p.get("opening_dividends_cents")
    if d is not None:
        if type(d) is not list or len(d) != (c.population + c.household_size - 1) // c.household_size or not get(
                c, "disposable_income_budget"):
            raise ValueError("opening_dividends_cents needs one amount per household and the net-income budget")
        for x in d:
            bounded(x, "opening dividend", 0, 2**62)
    if get(c, "bank_payout") and (c.monetary_regime != "endogenous_deposit_v1" or c.deposit_bank_count < 2):
        raise ValueError("bank_payout requires a deposit-settlement bank network")
    if get(c, "disposable_income_budget") and not (c.macro_behaviour_policy or {}).get("consumption"):
        raise ValueError("disposable_income_budget requires the consumption budget rule")
    if get(c, "wage_slack") and c.wage_policy is None:
        raise ValueError("wage_slack requires a wage policy")
    if get(c, "payout") and not c.cost_basis_accounting_enabled:
        raise ValueError("payout requires cost-basis accounting")
    if get(c, "investment_finance") and (c.investment_policy is None or not c.credit_enabled):
        raise ValueError("investment_finance requires an investment policy and credit")
    if get(c, "unfilled_orders_signal") and (c.production_network is None or "logistics" in c.production_network):
        raise ValueError("unfilled_orders_signal requires just-in-time input purchases")


# --- trend -------------------------------------------------------------------

@lru_cache(maxsize=4096)
def growth(rate_bps, periods):
    """Compound growth in parts per billion, rounded down each period (exact integers)."""
    x = 10**9
    for _ in range(periods):
        x += x * rate_bps // BPS
    return x


def productivity(c, step):
    g = get(c, "trend")
    return 1 if g is None else growth(g["productivity_bps"], step) / 10**9


def unit_fee(c, step):
    """Per-unit production tax, indexed to the inflation target."""
    g, fee = get(c, "trend"), c.resource_extraction_fee_cents_per_unit
    return fee if g is None else (fee * growth(g["inflation_target_bps"], step) + 5 * 10**8) // 10**9


def quote_policy(c, step):
    """Pricing rule with trend inflation expected by price setters (unit costs grow at the
    target when wages follow trend) and the normal stock scaled to trend output."""
    g, p = get(c, "trend"), c.quote_policy
    if p is not None and get(c, "low_stock_raises_price"):
        p = dict(p, low_stock_raises_price=True)
    if g is None or p is None:
        return p
    x = growth(g["productivity_bps"], step)
    return dict(p, drift_bps=g["inflation_target_bps"],
                inventory_target_units=[n * x // 10**9 for n in p["inventory_target_units"]])


def entry_price(c, opening_prices, f):
    """First quote of a new firm: the lower median quote of the other slots in its sector.
    Without a trend the opening scenario price still describes the market."""
    nf = c.firms_per_sector
    k = f // nf
    others = sorted(int(opening_prices[g]) for g in range(k * nf, (k + 1) * nf) if g != f)
    if get(c, "trend") is None or not others:
        return c.sectors[k].price_cents
    return others[(len(others) - 1) // 2]


def entry_room(c, history, f):
    """Whether a vacant slot attracts a new firm: the sector's orders last quarter used
    enough of its capacity, or nobody is left to serve them."""
    limit = (c.macro_closure_policy or {}).get("entry_utilisation_bps")
    if limit is None or not history:
        return True
    k = f // c.firms_per_sector
    rows = [r for slot, r in history[-1].items() if int(slot) // c.firms_per_sector == k]
    capacity = sum(r["capacity"] for r in rows)
    return sum(r["sales"] + r["unmet"] for r in rows) * BPS >= capacity * limit


def wage_indexation(c, inflation):
    """Wage drift in bps before labour-market pressure."""
    g, k = get(c, "trend"), c.wage_policy["indexation_bps"]
    if g is None:
        return Fraction((inflation or 0) * k, BPS)
    target = g["inflation_target_bps"]
    surprise = 0 if inflation is None else inflation - target
    return g["productivity_bps"] + target + Fraction(surprise * k, BPS)


# --- ownership ---------------------------------------------------------------

def owner_pool(c, households):
    """Households that can own firms: the richest at genesis, or everyone (None)."""
    k = get(c, "owner_wealth_share_bps")
    if k is None:
        return None
    wealth = c.macro_behaviour_policy["initial_household_wealth_cents"]
    n = max(1, -(-households * k // BPS))
    return sorted(sorted(range(households), key=lambda h: (-wealth[h], h))[:n])


# --- sentiment ---------------------------------------------------------------

@lru_cache(maxsize=64)
def _sentiment_path(seed, persistence, blocks, stream=0):
    import numpy as np
    shocks = np.random.default_rng(np.random.SeedSequence([seed, 60317] + ([stream] if stream else []))).standard_normal(256 * blocks)
    rho, x, out = persistence / BPS, 0.0, []
    for e in shocks:
        x = rho * x + (1 - rho * rho) ** 0.5 * float(e)
        out.append(x)
    return tuple(out)


def sentiment_factor(c, step, kind):
    """Multiplier in bps (never negative): 10000 plus sentiment times the declared size."""
    g = get(c, "confidence")
    if g is None:
        return BPS
    x = _sentiment_path(c.seed, g["persistence_bps"], step // 256 + 1)[step]
    return max(0, BPS + round(x * g[kind + "_sd_bps"]))


@lru_cache(maxsize=256)
def _outlook_path(seed, persistence, sizes, weights, gain, steps, abroad):
    """Current mood of a sector's customers relative to its moving average, in bps."""
    x, average, out = _sentiment_path(seed, persistence, (steps - 1) // 256 + 1), None, []
    z = _sentiment_path(seed, abroad[0], (steps - 1) // 256 + 1, 2) if abroad else None
    for t in range(steps):
        level = BPS + round(x[t] * sum(a * b for a, b in zip(sizes, weights)) / BPS)
        level += round(z[t] * abroad[1] / BPS) if abroad else 0
        level = max(1, level)
        average = level if average is None else average
        out.append(BPS * level * BPS // max(1, round(average * BPS)))
        average += (level - average) * gain / BPS  # the memory of the sales forecast itself
    return tuple(out)


def outlook(c, step, f):
    g, s = get(c, "confidence"), get(c, "survey")
    if g is None or s is None:
        return BPS
    k = f // c.firms_per_sector
    z = get(c, "foreign") if "foreign_bps_by_sector" in s else None
    return _outlook_path(c.seed, g["persistence_bps"], (g["consumption_sd_bps"], g["investment_sd_bps"]),
                         (s["consumption_bps_by_sector"][k], s["investment_bps_by_sector"][k]),
                         c.business_cycle_policy["expectation_gain_bps"][f], 256 * (step // 256 + 1),
                         (z["demand_persistence_bps"], z["demand_sd_bps"] * s["foreign_bps_by_sector"][k]) if z else None)[step]


# --- household income -------------------------------------------------------

def houses(c):
    """Whether households buy homes: capital-type goods outside their consumption."""
    con = (c.macro_behaviour_policy or {}).get("consumption")
    return bool(con and c.macro_closure_policy is not None and c.capital_enabled and any(
        w and q.name == c.capital_input_sector for w, q in zip(con["sector_weights_bps"], c.sectors)))


def debt_correction(c, s):
    """Cents by which this quarter's social transfers fall short of their share of revenue."""
    r = get(c, "debt_rule")
    if r is None:
        return 0
    debt = sum(x["face"] + x.get("interest", 0) for x in s.deposit_bridge.market_book().values())
    g = get(c, "trend")
    output = r["annual_output_cents"]
    if g is not None:
        output = output * growth(g["productivity_bps"] + g["inflation_target_bps"], s.step) // 10**9
    return max(0, debt - output * r["reference_bps"] // BPS) * r["yearly_correction_bps"] // (4 * BPS)


def bond_income(c, step, households):
    """This quarter's yield on scheduled discount bonds, by holder; None without any."""
    rows = [r for r in (c.open_market_policy or {}).get("requests", ())
            if r["kind"] == "omo_household_issue" and "price_bps" in r
            and r["step"] < max(1, step) and step <= r["maturity"]]
    if not rows:
        return None
    out = [0] * households
    for r in rows:
        out[r["buyer"]] += (r["face"] - r["face"] * r["price_bps"] // BPS) // (r["maturity"] - r["step"])
    return out


def budget_income(c, s, income, taxes):
    """Income that enters the consumption budget this period."""
    if not get(c, "disposable_income_budget"):
        return income
    prior = s.behaviour_dividend_memory if s.step else get(c, "opening_dividends_cents")
    out = income - taxes
    earned = bond_income(c, s.step, len(income))
    if earned is not None:
        import numpy as np
        out = out + np.asarray(earned, dtype=out.dtype)
    if prior is not None:
        import numpy as np
        out = out + np.asarray(prior, dtype=out.dtype)
    return out


# --- stocks and investment plans --------------------------------------------

def desired_output(c, forecast, target, inventory, scale, mood=BPS):
    """Expected sales plus a partial correction of the stock gap (may be negative)."""
    k = get(c, "stock_adjustment_bps")
    if k is None:
        return target - inventory
    flow = -(-forecast // scale)
    gap = target - flow - inventory
    step = -(-abs(gap) * k // BPS)
    return flow * mood // BPS + (step if gap > 0 else -step)


def opening_plan(c, forecast, limit, scale):
    return min(limit, -(-forecast // scale)) if get(c, "opening_investment_plan") else 0


def investment_basis(c, row, scale):
    """Output that a past plan wants capital for."""
    if get(c, "capital_adjustment_bps") is None:
        return row["desired_output"]
    return min(row["recipe_limit"], -(-row["forecast"] // scale))


def capital_order(c, target, current, depreciated, expand, step):
    """Units of capital to order. With gradual adjustment: replacement plus a share of
    the gap between wanted capital and capital before this period's wear, in both
    directions, so firms wanting less capital replace less instead of nothing."""
    gap, k = max(0, target - current), get(c, "capital_adjustment_bps")
    if k is None:
        return gap if expand else min(gap, depreciated)
    if expand and 2 * current < target:
        return -(-target // 4)  # a new or very small firm builds its plant over about a year
    gap = target - current - depreciated
    move = -(-abs(gap) * k // BPS)
    order = depreciated + (move if expand else 0) if gap > 0 else max(0, depreciated - move)
    return order * sentiment_factor(c, step, "investment") // BPS


def capital_target(c, output, rate):
    """Desired capital; the loan rate moves it through the user cost of capital."""
    base = output * (1 + c.capital_target_buffer) / c.capital_output_per_unit
    g = get(c, "investment_finance")
    if g is None or rate is None or not g["user_cost_elasticity_bps"]:
        return ceil(base)
    reference = g["reference_rate_bps"] + g["depreciation_bps"]
    if not reference:
        return ceil(base)
    factor = 1 - Fraction(g["user_cost_elasticity_bps"], BPS) * (rate - g["reference_rate_bps"]) / reference
    exact = Fraction(output) * (1 + Fraction(str(c.capital_target_buffer))) / c.capital_output_per_unit
    return max(0, ceil(exact * factor))


def loan_amount(c, value, shortfall, headroom):
    """New borrowing for a capital purchase of ``value``: the cash shortfall, or the
    declared debt share when that is larger, never above the lending limit."""
    g = get(c, "investment_finance")
    share = 0 if g is None else value * g["debt_share_bps"] // BPS
    return max(shortfall, min(share, headroom))


# --- unfilled orders ---------------------------------------------------------

def split(units, sellers):
    base, extra = divmod(units, len(sellers))
    return {f: base + (j < extra) for j, f in enumerate(sellers) if base + (j < extra)}


def input_shares(c, s, network, production):
    """Largest output each buyer may supply itself for when an input is scarce."""
    n, limits = c.firms_per_sector, [int(x) for x in production]
    for k, name in enumerate(network.catalog.sector_outputs):
        stock = sum(int(s.inventory[f]) for f in range(k * n, k * n + n) if s.firm_active[f])
        needs = {b: i.required(int(production[b])) for b in range(len(production))
                 for i in network.recipes[b // n].inputs if i.commodity == name and int(production[b])}
        total = sum(needs.values())
        if total > stock:
            for b in needs:
                limits[b] = min(limits[b], int(production[b]) * stock // total)
    return limits


def competitive(c, s, sellers):
    """Sellers a buyer would really have considered: quotes within the price band."""
    band = (c.macro_closure_policy or {}).get("price_band_bps")
    if band is None:
        return list(sellers)
    low = min(int(s.prices[f]) for f in sellers)
    return [f for f in sellers if int(s.prices[f]) * BPS <= low * (BPS + band)]


def input_order(state, c, recipe, sector_of, buyer, requested, made):
    """Unfilled input order rows for one buyer whose batch was cut by missing stock."""
    nf, rows = c.firms_per_sector, []
    for inp in recipe.inputs:
        k = sector_of(inp.commodity)
        sellers = [g for g in range(k * nf, (k + 1) * nf) if state.firm_active[g]]
        if not sellers:
            continue
        price = min(int(state.prices[g]) for g in sellers)
        # Measured before this buyer settles its own reduced batch.
        stock = sum(int(state.inventory[g]) for g in sellers) - made * inp.numerator // inp.denominator
        wanted = (requested - made) * inp.numerator // inp.denominator
        cash = int(state.firm_cash[buyer]) - made * inp.numerator // inp.denominator * price
        units = min(max(0, wanted - max(0, stock)), max(0, cash) // max(1, price))
        if units:
            near = competitive(c, state, sellers)
            rows.append(dict(source="input", near=near, buyer=buyer, sector=k, requested=requested, made=made,
                             units=units, sellers=sellers))
    return rows


def public_orders(state, c, rows):
    """Government orders that had money but found no goods."""
    out, nf = [], c.firms_per_sector
    for r in rows or []:
        k = r["sector"]
        sellers = [g for g in range(k * nf, (k + 1) * nf) if state.firm_active[g]]
        if not sellers or not r["unfilled"]:
            continue
        price = min(int(state.prices[g]) for g in sellers)
        units = min(r["unfilled"], min(r["closing_cash"], r["unspent"]) // max(1, price))
        if units:
            out.append(dict(source="public", near=competitive(c, state, sellers), buyer=r["order"], sector=k, requested=r["units"],
                            made=r["delivered"], units=units, sellers=sellers))
    return out


def basket(c):
    """Most units a household buys in one visit to a shop."""
    return (c.macro_closure_policy or {}).get("basket_units", 1)


def household_orders(state, c, funded_demand):
    """Funded household purchases that met empty shelves, one row per sector."""
    out, nf = [], c.firms_per_sector
    for k, units in sorted(Counter(e["sector"] for e in funded_demand).items()):
        sellers = [g for g in range(k * nf, (k + 1) * nf) if state.firm_active[g]]
        out.append(dict(source="household", near=[], buyer=None, sector=k, requested=units, made=0, units=units,
                        sellers=sellers))
    return out


def unmet_by_firm(rows, funded_demand=()) -> Counter:
    """Unmet demand credited to each firm; ``rows`` is None when the rule is off."""
    if rows is None:
        return Counter(e["firm"] for e in funded_demand)
    total = Counter()
    for r in rows:
        total.update(split(r["units"], r["sellers"]))
    return total


def price_pressure(rows, funded_demand=()) -> Counter:
    """Unmet demand that moves each firm's own quote.

    A household shortage raises the quote of the cheapest seller the household could
    afford (its first choice), not of sellers it could never buy from; crediting it
    to every seller let the price of a firm without customers spiral upwards.
    Input and government shortages are shared by the sellers within the price band.
    """
    total = Counter(e["firm"] for e in funded_demand)
    for r in rows or []:
        if r["source"] != "household":
            total.update(split(r["units"], r["near"]))
    return total


# --- choice of seller ----------------------------------------------------------

def rank_sellers(c, s, sellers, reserved=None):
    """Sellers in the order a buyer tries them; None when the rule is off."""
    band = (c.macro_closure_policy or {}).get("price_band_bps")
    if band is None:
        return None
    stock = {f: int(s.inventory[f]) - (reserved or {}).get(f, 0) for f in sellers}
    price = {f: int(s.prices[f]) for f in sellers}
    stocked = [price[f] for f in sellers if stock[f] > 0]
    limit = min(stocked) * (BPS + band) if stocked else -1
    return sorted(sellers, key=lambda f: (0, -stock[f], price[f], f) if price[f] * BPS <= limit and stock[f] > 0
                  else (1, price[f], (f + s.step) % len(s.prices), f))


def input_quota(c, s, sellers, buyer, units):
    """First-round share of an input order per competitive seller; None when the rule is off."""
    if not get(c, "split_input_orders"):
        return None
    active = [f for f in sellers if s.firm_active[f] and f != buyer and int(s.inventory[f]) > 0]
    near = competitive(c, s, active) if active else []
    stock = sum(int(s.inventory[f]) for f in near)
    return {f: -(-units * int(s.inventory[f]) // stock) for f in near}


# --- scarce goods ------------------------------------------------------------

def public_reservation(c, s, sector, household_units):
    """Units per firm that households leave for this period's government orders.

    With enough stock nothing binds. When stock is short, government keeps
    order / (order + household demand) of it, spread over firms by their stock.
    """
    nf = c.firms_per_sector
    firms = [f for f in range(sector * nf, (sector + 1) * nf) if s.firm_active[f]]
    if not get(c, "public_goods_priority") or not firms:
        return {}
    price = min(int(s.prices[f]) for f in firms)
    order = sum(min(r["units"], r["budget_cents"] // max(1, price)) for r in c.public_budget["orders"]
                if r["step"] == s.step and r["sector"] == sector)
    order = min(order, int(s.gov_cash) // max(1, price))
    stock = sum(int(s.inventory[f]) for f in firms)
    if not order or not stock:
        return {}
    keep = min(order, stock * order // (order + max(0, int(household_units))))
    out = {f: keep * int(s.inventory[f]) // stock for f in firms}
    return {f: n for f, n in out.items() if n}


# --- payouts -----------------------------------------------------------------

def payout(c, *, proposed, cash, costs, inventory_basis, capital_basis, principal, interest):
    """Dividend proposal of one firm: (paid, liquidity target)."""
    g = get(c, "payout")
    share = Fraction(1, c.credit_term_periods) if get(c, "no_prepayment") else Fraction(str(c.credit_repayment_fraction or 0))
    service = ceil(principal * share) + interest
    liquidity = (costs + service) * g["liquidity_quarters_bps"] // BPS
    excess = max(0, cash - liquidity)
    wanted = max(proposed, excess * g["excess_payout_bps"] // BPS)
    equity = cash + inventory_basis + capital_basis - principal - interest
    if not costs:
        return 0, liquidity  # nothing produced yet: no profit to distribute
    # Creditors come first: owners receive nothing that would push equity below the
    # declared share of what the firm would own afterwards.
    floor = g["min_equity_bps"]
    assets = cash + inventory_basis + capital_basis
    spare = (equity * BPS - floor * assets) // (BPS - floor)
    return max(0, min(wanted, excess, equity, spare)), liquidity


# --- opening credit and bank payouts -----------------------------------------

def opening_tranches(c, cents):
    """(remaining term, amount) of one firm's opening loans; one new loan without a schedule."""
    rows = get(c, "opening_credit").get("tranches")
    if not rows:
        return [(c.credit_term_periods, cents)]
    total, out, done, seen = sum(r["weight"] for r in rows), [], 0, 0
    for r in rows:
        seen += r["weight"]
        part = cents * seen // total - done
        done += part
        if part:
            out.append((r["term"], part))
    return out


def opening_settlement(c, firm_cash):
    """(loans per firm, transfers) of the declared opening credit; transfers fill
    household receipts in order, firm by firm."""
    o, nf = get(c, "opening_credit"), c.firms_per_sector
    loans = [o["loan_cents_by_sector"][f // nf] for f in range(len(firm_cash))]
    transfers, h, due = [], 0, list(o["household_receipts_cents"])
    for f, (cash, loan) in enumerate(zip(firm_cash, loans, strict=True)):
        left = cash + loan - o["firm_cash_cents_by_sector"][f // nf]
        while left:
            while not due[h]:
                h += 1
            n = min(left, due[h])
            transfers.append((f, h, n))
            left -= n
            due[h] -= n
    return loans, transfers


def bank_payout(c, equity, assets):
    g = get(c, "bank_payout")
    return max(0, equity - assets * g["capital_target_bps"] // BPS) * g["excess_payout_bps"] // BPS


def pay_bank_owners(c, s):
    """Credit bank dividends to the owners' deposits; returns (per household, decisions)."""
    from civitas.monetary_ledger import Posting, claim, equity as equity_account
    paid, rows, bridge = [0] * len(s.household_cash), [], s.deposit_bridge
    for bank, book in sorted(bridge.bank_books().items()):
        assets = book["principal"] + book.get("treasury_bill_assets", 0)
        total = bank_payout(c, book["equity"], assets)
        rows.append(dict(bank=bank, equity=book["equity"], assets=assets, paid=total if book["owners"] else 0))
        for h, n in split(total, book["owners"]).items() if book["owners"] and total else ():
            ident = bridge._checked_deposit(s, "household", h)
            r = bridge.ledger.position(ident)
            if r["debtor"] != bank:
                raise AssertionError("bank owner holds the deposit at another bank")
            bridge.ledger.transact(sequence=bridge.ledger.next_sequence, step=s.step, kind="deposit_interest_credit",
                                   reference="bank_owner_dividend", postings=(
                                       Posting(claim(ident, "asset"), n), Posting(claim(ident, "liability"), -n),
                                       Posting(equity_account(r["creditor"], "CIV"), -n),
                                       Posting(equity_account(bank, "CIV"), n)))
            bridge._sync(s, "household", h, ident)
            bridge._trace(s, "bank", 0, "household", h, n, "bank_owner_dividend")
            paid[h] += n
    return paid, rows


# --- wages -------------------------------------------------------------------

def slack(c, prior):
    """Unemployed workers that press on wages; negative in a tight labour market."""
    g = get(c, "wage_slack")
    if g is None:
        return max(0, prior["workforce"] - prior["employed"])
    unemployed = max(0, prior["workforce"] - prior["employed"] - prior["public_employed"])
    return unemployed - floor(Fraction(prior["workforce"] * g["normal_unemployment_bps"], BPS))


# --- independent audit -------------------------------------------------------

def audit(c, s, period, opening_cash, cycle_rows, opening_banks=None) -> None:
    """Replay closure decisions from executed cash and goods events."""
    if c.macro_closure_policy is None:
        return
    m = period.metrics
    def require(ok, message):
        if not ok:
            raise AssertionError("macro closure: " + message)
    made = Counter()
    for e in period.physical_transactions:
        if e["kind"] == "manufacture":
            made[e["firm"]] += e["units"]
    nf = c.firms_per_sector
    for e in period.lifecycle_transactions:
        if e["kind"] == "firm_reentry":
            require(entry_room(c, s.business_cycle_history, e["firm"]), "entry into a sector with idle capacity")
    if get(c, "debt_rule"):
        paid = sum(e["cents"] for e in period.transactions if e["reason"] == "transfer")
        share = Fraction(str(c.redistribution_share)) * m["government_tax_revenue_cents"]
        require(paid <= max(0, floor(share) - m["fiscal_debt_correction_cents"]) + 1, "transfers exceed the debt rule")
    rows = m.get("unfilled_orders", [])
    require(not rows or get(c, "unfilled_orders_signal") is not None, "orders recorded while the rule is off")
    seen = set()
    if get(c, "unfilled_orders_signal"):
        require({r["sector"] for r in rows if r["source"] == "household"}
                == {e["sector"] for e in m["business_cycle_funded_unmet"]}, "household shortage missing")
    public = {r["order"]: r for r in m["public_budget_orders"]}
    for r in rows:
        key = r["source"], r["buyer"], r["sector"]
        require(key not in seen and r["units"] > 0 and all(f // nf == r["sector"] for f in r["sellers"]), "order identity")
        seen.add(key)
        require(set(r["near"]) <= set(r["sellers"]), "price signal outside the market")
        if r["source"] == "input":
            row = cycle_rows[str(r["buyer"])]
            require(r["made"] == made[r["buyer"]] and r["requested"] <= row["planned_output"]
                    and r["made"] < r["requested"], "input order exceeds the plan or misstates output")
        elif r["source"] == "household":
            require(r["units"] == sum(e["sector"] == r["sector"] for e in m["business_cycle_funded_unmet"]),
                    "household shortages differ from funded demand")
        elif r["source"] == "export":
            q = m["export_order"]
            require(r["units"] == q["unfilled"] and r["made"] == q["delivered"], "export order differs")
        else:
            q = public[r["buyer"]]
            require(r["units"] <= q["unfilled"] and r["made"] == q["delivered"], "government order differs")
    if get(c, "payout"):
        paid, cash = Counter(), dict(enumerate(opening_cash))
        phase = next(x for x in m["macro_chronology"]["phases"] if x["phase"] == "distributions_and_savings")
        start = phase["streams"]["cash"]["start"]
        for i, e in enumerate(period.transactions):
            if e["reason"] == "dividend":
                paid[e["source_id"]] += e["cents"]
            if i < start:
                if e["source"] == "firm":
                    cash[e["source_id"]] -= e["cents"]
                if e["destination"] == "firm":
                    cash[e["destination_id"]] += e["cents"]
        decisions = {r["firm"]: r for r in m["payout_decisions"]}
        require(set(paid) <= set(decisions), "dividend without a decision")
        for f, r in decisions.items():
            require(r["cash"] == cash[f], "payout cash differs from executed flows")
            require(paid[f] == (r["paid"] if len(s.firm_owner_households[f]) or paid[f] else 0), "payout differs from cash paid")
            args = {k: r[k] for k in ("proposed", "cash", "costs", "inventory_basis", "capital_basis", "principal", "interest")}
            require((r["paid"], r["liquidity"]) == payout(c, **args), "payout decision")
    phases = {x["phase"]: x["streams"] for x in m["macro_chronology"]["phases"]}
    moved = [(e["source_id"], e["destination_id"], e["cents"]) for e in period.transactions
             if e["reason"] == "firm_opening_distribution"]
    if get(c, "opening_credit") and s.step == 1:
        loans, transfers = opening_settlement(c, opening_cash)
        stream = phases["debt_service"]["cash"]
        lent = Counter()
        for e in period.transactions[stream["start"]:stream["stop"]]:
            if e["reason"] == "bank_loan_origination":
                lent[e["destination_id"]] += e["cents"]
        require(moved == transfers and lent == Counter({f: n for f, n in enumerate(loans) if n}), "opening credit")
    else:
        require(not moved, "opening distribution after the first period")
    payouts = any(e["reason"] == "bank_owner_dividend" for e in period.transactions)
    if not get(c, "bank_payout"):
        require(not payouts, "bank dividend while the rule is off")
        return
    count, cut = c.deposit_bank_count, phases["resolution"]["cash"]["start"]
    lender = [f"bank:{(f + int(c.deposit_cross_bank_credit)) % count}" for f in range(len(opening_cash))]
    book = {b: dict(equity=r["equity"], assets=r["principal"] + r.get("treasury_bill_assets", 0))
            for b, r in opening_banks.items()}
    for e in period.transactions[:cut]:
        if e["reason"] == "bank_loan_origination":
            book[lender[e["destination_id"]]]["assets"] += e["cents"]
        elif e["reason"] == "bank_loan_repayment":
            book[lender[e["source_id"]]]["assets"] -= e["cents"]
    for e in period.financial_transactions[:phases["resolution"]["financial"]["start"]]:
        b = book[lender[e["borrower_firm"]]] if "borrower_firm" in e else None
        if e["kind"] == "interest_accrual":
            b["equity"] += e["cents"]
        elif e["kind"] in ("principal_default", "interest_default"):
            b["equity"] -= e["cents"]
            b["assets"] -= e["cents"] if e["kind"] == "principal_default" else 0
    expected = Counter()
    for r in m["bank_payout_decisions"]:
        b, owners = book[r["bank"]], opening_banks[r["bank"]]["owners"]
        require((r["equity"], r["assets"]) == (b["equity"], b["assets"]), "bank payout base differs from executed flows")
        require(r["paid"] == bank_payout(c, b["equity"], b["assets"]), "bank payout decision")
        expected.update(split(r["paid"], owners))
    actual = Counter()
    for e in period.transactions:
        if e["reason"] == "bank_owner_dividend":
            actual[e["destination_id"]] += e["cents"]
    require(+expected == actual, "bank dividend differs from the decision")
