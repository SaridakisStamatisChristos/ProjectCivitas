"""Income-expenditure closure rules (opt-in, ``macro_closure_policy`` schema 1).

The first euro-area genesis collapsed for reasons that were rule errors, not
economic outcomes. Each rule below repairs one of them and can be switched on
or off separately, so its effect can be measured by ablation:

``disposable_income_budget``  households budget from after-tax income plus the
    dividends received at the end of the previous period. (The original budget
    used gross wages and never saw a dividend.)
``stock_adjustment_bps``      firms close this share of the gap between actual
    and desired stock per period, instead of all of it at once.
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
    "reference_rate_bps"}: part of external capital purchases is financed by
    new loans, and desired capital falls as the loan rate raises the user cost
    of capital.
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
from math import ceil, floor

from civitas.monetary_ledger import bounded

BPS = 10000
FLAGS = ("disposable_income_budget", "opening_investment_plan", "unfilled_orders_signal",
         "public_goods_priority")
GROUPS = {"wage_slack": {"normal_unemployment_bps": (0, BPS)},
          "payout": {"liquidity_quarters_bps": (0, 40 * BPS), "excess_payout_bps": (1, BPS)},
          "investment_finance": {"debt_share_bps": (0, BPS), "user_cost_elasticity_bps": (0, 5 * BPS),
                                 "reference_rate_bps": (0, BPS)}}
KEYS = {"schema_version", "stock_adjustment_bps", "opening_treasury_cents", *FLAGS, *GROUPS}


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


# --- household income -------------------------------------------------------

def budget_income(c, s, income, taxes):
    """Income that enters the consumption budget this period."""
    if not get(c, "disposable_income_budget"):
        return income
    prior = s.behaviour_dividend_memory
    out = income - taxes
    if prior is not None:
        import numpy as np
        out = out + np.asarray(prior, dtype=out.dtype)
    return out


# --- stocks and investment plans --------------------------------------------

def desired_output(c, forecast, target, inventory, scale):
    """Expected sales plus a partial correction of the stock gap (may be negative)."""
    k = get(c, "stock_adjustment_bps")
    if k is None:
        return target - inventory
    flow = -(-forecast // scale)
    gap = target - flow - inventory
    step = -(-abs(gap) * k // BPS)
    return flow + (step if gap > 0 else -step)


def opening_plan(c, forecast, limit, scale):
    return min(limit, -(-forecast // scale)) if get(c, "opening_investment_plan") else 0


def capital_target(c, output, rate):
    """Desired capital; the loan rate moves it through the user cost of capital."""
    base = output * (1 + c.capital_target_buffer) / c.capital_output_per_unit
    g = get(c, "investment_finance")
    if g is None or rate is None or not g["user_cost_elasticity_bps"]:
        return ceil(base)
    reference = g["reference_rate_bps"] + Fraction(str(c.capital_depreciation_rate)) * BPS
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
            rows.append(dict(source="input", buyer=buyer, sector=k, requested=requested, made=made,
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
            out.append(dict(source="public", buyer=r["order"], sector=k, requested=r["units"],
                            made=r["delivered"], units=units, sellers=sellers))
    return out


def household_orders(state, c, funded_demand):
    """Funded household purchases that met empty shelves, one row per sector."""
    out, nf = [], c.firms_per_sector
    for k, units in sorted(Counter(e["sector"] for e in funded_demand).items()):
        sellers = [g for g in range(k * nf, (k + 1) * nf) if state.firm_active[g]]
        out.append(dict(source="household", buyer=None, sector=k, requested=units, made=0, units=units,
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
    Input and government orders have no such buyer-specific budget and are shared.
    """
    total = Counter(e["firm"] for e in funded_demand)
    for r in rows or []:
        if r["source"] != "household":
            total.update(split(r["units"], r["sellers"]))
    return total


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
    term = c.credit_repayment_fraction or 0
    service = ceil(principal * Fraction(str(term))) + interest
    liquidity = (costs + service) * g["liquidity_quarters_bps"] // BPS
    excess = max(0, cash - liquidity)
    wanted = max(proposed, excess * g["excess_payout_bps"] // BPS)
    equity = cash + inventory_basis + capital_basis - principal - interest
    return max(0, min(wanted, excess, equity)), liquidity


# --- wages -------------------------------------------------------------------

def slack(c, prior):
    """Unemployed workers that press on wages; negative in a tight labour market."""
    g = get(c, "wage_slack")
    if g is None:
        return max(0, prior["workforce"] - prior["employed"])
    unemployed = max(0, prior["workforce"] - prior["employed"] - prior["public_employed"])
    return unemployed - floor(Fraction(prior["workforce"] * g["normal_unemployment_bps"], BPS))


# --- independent audit -------------------------------------------------------

def audit(c, s, period, opening_cash, cycle_rows) -> None:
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
        if r["source"] == "input":
            row = cycle_rows[str(r["buyer"])]
            require(r["made"] == made[r["buyer"]] and r["requested"] <= row["planned_output"]
                    and r["made"] < r["requested"], "input order exceeds the plan or misstates output")
        elif r["source"] == "household":
            require(r["units"] == sum(e["sector"] == r["sector"] for e in m["business_cycle_funded_unmet"]),
                    "household shortages differ from funded demand")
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
