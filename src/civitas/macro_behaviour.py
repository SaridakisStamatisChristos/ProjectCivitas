"""R2 behaviour rules (opt-in, ``macro_behaviour_policy`` schema 1).

Households spend from income and wealth instead of the legacy fixed-probability
single-unit demand:

    budget_h = floor(mpc_income_h * income_h) + floor(mpc_wealth_h * liquid_h)

``income_h`` is the household's cash income already received this period
(wages, transfers, dividends; realised flows only, no look-ahead) and
``liquid_h`` its spendable cash plus savings at the start of consumption.
Propensities are heterogeneous: each household draws them once, from a named
deterministic substream of the scenario seed, uniformly inside declared bounds.
The draw is a pure function of (seed, household id), so it needs no
checkpoint state and never touches the simulation RNG.

The budget is split across sectors by declared weights and converted to units
at the cheapest active quote seen when consumption opens. Each unit is still an
ordinary engine purchase: actual inventory, actual settlement and actual audits.
A household never spends more than its budget plus half a unit, or its cash; unspent budget stays
in the household (it is saving, not destroyed).

Optional ``opening_inventory_units`` (per firm, by sector) endows each firm with
finished stock at genesis, valued at its opening quote and recorded as
pre-genesis output, so an economy can start mid-flow instead of empty.
Optional ``planning_baseline_units`` (household units per sector per period) is
the firms' opening demand expectation: it replaces the legacy
``households x demand_probability`` baseline that seeds first-period plans and
the input-order forecast. Later periods use the adaptive business-cycle
forecast from realised sales, exactly as before.

Optional ``initial_household_wealth_cents`` sets each household's opening cash
(a list, one entry per household) instead of one value for everyone, so a
genesis can match an observed wealth distribution. ``opening_firm_cash_cents``
(per firm, by sector) does the same for firms, whose cost bases differ by sector. Money is not created: the
opening endowment is part of the declared initial conditions, exactly like the
legacy scalar.
"""
from __future__ import annotations

import numpy as np

SUBSTREAM = 7351


def validate(c) -> None:
    p = c.macro_behaviour_policy
    if p is None:
        return
    if type(p) is not dict or p.get("schema_version") != 1:
        raise ValueError("macro_behaviour_policy schema_version 1 required")
    allowed = {"schema_version", "consumption", "initial_household_wealth_cents",
               "opening_inventory_units", "planning_baseline_units", "opening_capital_units",
               "opening_firm_cash_cents", "input_aware_hiring"}
    if set(p) - allowed:
        raise ValueError(f"unknown macro_behaviour_policy keys {sorted(set(p) - allowed)}")
    con = p.get("consumption")
    if con is not None:
        keys = {"mpc_income_bps", "mpc_wealth_bps", "sector_weights_bps", "max_units_per_sector"}
        if type(con) is not dict or not keys <= set(con) <= keys | {"income_smoothing_bps"}:
            raise ValueError(f"consumption requires {sorted(keys)} (optional income_smoothing_bps)")
        sm = con.get("income_smoothing_bps")
        if sm is not None and (type(sm) is not int or not 1 <= sm <= 10000):
            raise ValueError("income_smoothing_bps must be an integer in 1..10000")
        for name in ("mpc_income_bps", "mpc_wealth_bps"):
            lo, hi = con[name]
            if any(type(x) is not int for x in (lo, hi)) or not 0 <= lo <= hi <= 10000:
                raise ValueError(f"{name} must be integer bounds within 0..10000")
        w = con["sector_weights_bps"]
        if (type(w) is not list or len(w) != len(c.sectors) or any(type(x) is not int or x < 0 for x in w)
                or sum(w) != 10000):
            raise ValueError("sector_weights_bps must give one nonnegative integer per sector summing to 10000")
        if type(con["max_units_per_sector"]) is not int or not 1 <= con["max_units_per_sector"] <= 1000:
            raise ValueError("max_units_per_sector must be an integer in 1..1000")
    if "input_aware_hiring" in p and (type(p["input_aware_hiring"]) is not bool or c.production_network is None):
        raise ValueError("input_aware_hiring must be a boolean and requires a production network")
    if p.get("opening_capital_units") is not None and not c.capital_enabled:
        raise ValueError("opening_capital_units requires the capital model")
    for name in ("opening_inventory_units", "planning_baseline_units", "opening_capital_units",
                 "opening_firm_cash_cents"):
        v = p.get(name)
        if v is not None and (type(v) is not list or len(v) != len(c.sectors)
                              or any(type(x) is not int or not 0 <= x < 2**40 for x in v)):
            raise ValueError(f"{name} needs one nonnegative integer per sector")
    if p.get("planning_baseline_units") is not None and c.production_network is None:
        raise ValueError("planning_baseline_units requires a production network")
    wealth = p.get("initial_household_wealth_cents")
    if wealth is not None:
        h = (c.population + c.household_size - 1) // c.household_size
        if (type(wealth) is not list or len(wealth) != h
                or any(type(x) is not int or not 0 <= x < 2**62 for x in wealth)):
            raise ValueError("initial_household_wealth_cents needs one nonnegative integer per household")
        if c.demography is not None:
            raise ValueError("per-household opening wealth is not yet supported with demography")


def opening_household_cash(c, h: int) -> np.ndarray:
    p = c.macro_behaviour_policy
    if p is not None and p.get("initial_household_wealth_cents") is not None:
        return np.asarray(p["initial_household_wealth_cents"], dtype=np.int64)
    return np.full(h, c.initial_household_cash_cents, dtype=np.int64)


def propensities(c, households: int) -> tuple[np.ndarray, np.ndarray]:
    """Per-household (income, wealth) propensities in basis points."""
    con = c.macro_behaviour_policy["consumption"]
    rng = np.random.default_rng(np.random.SeedSequence([c.seed, SUBSTREAM]))
    u = rng.random((households, 2))
    from civitas.macro_closure import get
    if get(c, "thrift_by_wealth"):
        # Same draws, reassigned: the lowest propensities go to the largest opening wealth.
        opening = opening_household_cash(c, households)
        rank = np.argsort(-opening, kind="stable")
        ordered = np.sort(u, axis=0)
        u = np.empty_like(ordered)
        u[rank] = ordered
    lo, hi = con["mpc_income_bps"]
    income = lo + np.floor(u[:, 0] * (hi - lo + 1)).astype(np.int64)
    lo, hi = con["mpc_wealth_bps"]
    wealth = lo + np.floor(u[:, 1] * (hi - lo + 1)).astype(np.int64)
    return np.minimum(income, con["mpc_income_bps"][1]), np.minimum(wealth, con["mpc_wealth_bps"][1])


def smoothing(c):
    con = (c.macro_behaviour_policy or {}).get("consumption") or {}
    return con.get("income_smoothing_bps")


def remembered_income(c, s, income: np.ndarray) -> np.ndarray:
    """Smoothed (permanent) income: m_t = (k*y_t + (10000-k)*m_{t-1}) // 10000.

    The first observation initialises the memory. State lives in
    ``s.behaviour_income_memory`` (checkpointed). Without smoothing this is the
    current income, exactly as before.
    """
    k = smoothing(c)
    inc = np.maximum(np.asarray(income, dtype=np.int64), 0)
    if k is None:
        return inc
    prev = s.behaviour_income_memory
    if prev is None or len(prev) != len(inc):
        memory = inc.copy()
    else:
        memory = (inc * k + np.asarray(prev, dtype=np.int64) * (10000 - k)) // 10000
    s.behaviour_income_memory = [int(x) for x in memory]
    return memory


def budgets(c, s, income: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Consumption budgets, income component and wealth component (all int64 cents)."""
    H = len(s.household_cash)
    mpc_y, mpc_w = propensities(c, H)
    inc = remembered_income(c, s, income)
    liquid = s.household_cash.astype(np.int64) + s.household_savings.astype(np.int64)
    if s.step == 0 and c.open_market_policy is not None:
        # Deposits that genesis bond purchases take at the end of the first quarter are not spendable.
        for r in c.open_market_policy["requests"]:
            if r["step"] == 0 and r["kind"] == "omo_household_issue":
                liquid[r["buyer"]] -= r["face"] * r.get("price_bps", 10000) // 10000
    from_income = (inc * mpc_y) // 10000
    from_wealth = (np.maximum(liquid, 0) * mpc_w) // 10000
    from civitas.macro_closure import caution_factor, saving_factor, sentiment_factor
    mood = sentiment_factor(c, s.step, "consumption") * saving_factor(c, s) // 10000 * caution_factor(c, s) // 10000
    if mood != 10000:
        from_income, from_wealth = from_income * mood // 10000, from_wealth * mood // 10000
    return from_income + from_wealth, from_income, from_wealth


def planned_units(c, budget: np.ndarray, sector: int, reference_price: int | None) -> np.ndarray:
    con = c.macro_behaviour_policy["consumption"]
    if reference_price is None or reference_price <= 0:
        return np.zeros(len(budget), dtype=np.int64)
    weight, whole = con["sector_weights_bps"][sector], 10000
    if c.macro_closure_policy is not None and not c.macro_closure_policy.get("homes_apart"):
        # ``budget`` is what earlier sectors left over, so weights apply to what remains.
        whole = max(1, sum(con["sector_weights_bps"][sector:]))
    share = (np.maximum(budget, 0) * weight) // whole
    # Nearest whole unit (not floor): goods are discrete, and always rounding down
    # would silently drop up to one unit of intended spending per household and
    # sector each period. Spending may exceed the budget by at most half the
    # reference quote (see ``tolerance``) and never exceeds cash.
    half = reference_price // 2
    if (c.macro_closure_policy or {}).get("spread_rounding"):
        # Most households earn the same wage, so rounding at one common point made thousands of
        # purchases appear or vanish together. Each household rounds at its own fixed point.
        half = np.array([h * 6180339887 % 10**10 * reference_price // 10**10 for h in range(len(budget))], dtype=np.int64)
    return np.minimum((share + half) // reference_price, con["max_units_per_sector"])


def tolerance(reference_price: int | None, c=None) -> int:
    if c is not None and (c.macro_closure_policy or {}).get("spread_rounding"):
        return reference_price or 0
    return 0 if not reference_price else reference_price // 2


def purchase_order(randomized_order, units: np.ndarray) -> list[int]:
    """Round-robin: every household with a remaining planned unit buys one per round."""
    base = [int(h) for h in randomized_order]
    out = []
    for r in range(int(units.max(initial=0))):
        out.extend(h for h in base if units[h] > r)
    return out


def genesis_output_value(c) -> int:
    """Reference value of declared opening stock, recorded as pre-genesis output."""
    units = (c.macro_behaviour_policy or {}).get("opening_inventory_units")
    if units is None:
        return 0
    return sum(u * c.firms_per_sector * sec.price_cents for u, sec in zip(units, c.sectors, strict=True))


def feasible_input_units(c, s, f, history) -> int | None:
    """Units firm ``f`` can expect to source this period (input-aware hiring).

    For each recipe input: its equal share of the upstream sector's opening
    inventory plus that sector's production in the previous period (observed,
    no look-ahead), converted by the recipe ratio. None means unconstrained.
    """
    from civitas.production_network import ProductionNetwork
    if not (c.macro_behaviour_policy or {}).get("input_aware_hiring"):
        return None
    net = ProductionNetwork.from_scenario(c)
    nf = c.firms_per_sector
    recipe = net.recipes[f // nf]
    if not recipe.inputs:
        return None
    last = history[-1] if history else {}
    best = None
    for inp in recipe.inputs:
        k = net.catalog.sector_outputs.index(inp.commodity)
        firms = range(k * nf, (k + 1) * nf)
        stock = sum(int(s.inventory[g]) for g in firms)
        flow = sum(int(last.get(str(g), {}).get("production", 0)) for g in firms)
        share = (stock + flow) // nf
        units = share * inp.denominator // inp.numerator
        best = units if best is None else min(best, units)
    return best
