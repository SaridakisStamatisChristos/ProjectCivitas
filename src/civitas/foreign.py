"""Trade with the rest of the world: imported inputs, exports, and outside shocks.

One external institution holds an ordinary deposit at a resident bank. Firms pay it for
imported inputs with every unit they make; it spends that deposit on final goods. Money
therefore leaves and returns through the audited ledger and is never created or destroyed
here. The deposit is not part of broad money, as in the euro-area definition.

Declared in ``macro_closure_policy["foreign"]``:

``opening_cents``              the external deposit at genesis (part of opening money).
``energy_cents_per_unit``      energy and other imports used per unit of output, at genesis
``other_cents_per_unit``       prices. Quantities per unit are fixed (no substitution).
``export_budget_cents``        what the rest of the world spends per quarter at genesis. It
                               follows trend nominal growth, so export volumes fall when
                               domestic prices outrun it (price elasticity of one).
``recycling_bps``              share of the gap between the deposit and its opening size (indexed)
                               that is spent on top, or saved, each quarter.
``energy_persistence_bps``, ``energy_sd_bps``   AR(1) shock to the log energy price.
``demand_persistence_bps``, ``demand_sd_bps``   AR(1) shock to foreign spending.
``energy_path``                optional list of {step, bps}: from each step the energy price
                               is this multiple of trend and the random shock is off. Used to
                               replay a historical episode.
``demand_path``                the same for foreign spending.

``macro_closure_policy["credit_spread"]`` {"persistence_bps", "sd_bps"} adds one AR(1)
shock, in bps per quarter, to every bank's lending quote; an optional "path" replaces it.

Shocks are pure functions of the scenario seed: they never react to the economy.
Limits: imports are not repriced by an exchange rate, foreign prices grow at the inflation
target apart from energy, and only final goods are exported.
"""
from __future__ import annotations

from collections import Counter
from math import exp

from civitas.macro_closure import BPS, _sentiment_path, get, growth
from civitas.monetary_ledger import I64_MAX, bounded
from civitas.numeric import add_at

STREAMS = {"energy": 1, "demand": 2, "credit": 3}
FIELDS = {"opening_cents", "energy_cents_per_unit", "other_cents_per_unit", "export_budget_cents",
          "recycling_bps", "energy_persistence_bps", "energy_sd_bps", "demand_persistence_bps", "demand_sd_bps"}


def declared_path(rows, low):
    previous = -1
    for r in rows:
        if type(r) is not dict or set(r) != {"step", "bps"}:
            raise ValueError("invalid declared path")
        bounded(r["step"], "path step", previous + 1)
        bounded(r["bps"], "path value", low, 100 * BPS)
        previous = r["step"]


def on_path(rows, step):
    """Latest declared value, or None before the first."""
    seen = [r["bps"] for r in rows or () if r["step"] <= step]
    return seen[-1] if seen else None


def validate(c):
    p = c.macro_closure_policy or {}
    f, s = p.get("foreign"), p.get("credit_spread")
    if f is not None:
        if type(f) is not dict or set(f) - {"energy_path", "demand_path"} != FIELDS:
            raise ValueError("invalid foreign sector fields")
        for k in FIELDS:
            bounded(f[k], k, 0, BPS - 1 if "persistence" in k else BPS if k.endswith("bps") else I64_MAX)
        declared_path(f.get("energy_path", []), 1)
        declared_path(f.get("demand_path", []), 0)
        if c.monetary_regime != "endogenous_deposit_v1" or c.deposit_resolution is not None:
            raise ValueError("foreign trade requires the deposit economy without bank resolution")
    if s is not None:
        if type(s) is not dict or set(s) - {"path"} != {"persistence_bps", "sd_bps"} or c.market_rate_policy is None:
            raise ValueError("credit_spread needs persistence_bps, sd_bps and market lending rates")
        bounded(s["persistence_bps"], "spread persistence", 0, BPS - 1)
        bounded(s["sd_bps"], "spread size", 0, BPS)
        declared_path(s.get("path", []), 0)


def policy(c):
    return get(c, "foreign")


def shock(c, step, name, persistence):
    # The same innovations as a stationary path, but starting from nothing: genesis is at rest.
    path = _sentiment_path(c.seed, persistence, step // 256 + 1, STREAMS[name])
    return path[step] - path[0] * (persistence / BPS) ** step


def _indexed(c, cents, step, volumes):
    g = get(c, "trend")
    if g is None:
        return cents
    rate = g["inflation_target_bps"] + (g["productivity_bps"] if volumes else 0)
    return (cents * growth(rate, step) + 5 * 10**8) // 10**9


def energy_bps(c, step):
    """Energy price relative to its trend."""
    p = policy(c)
    rows = [r["bps"] for r in p.get("energy_path", []) if r["step"] <= step]
    if rows:
        return rows[-1]
    return max(1, round(BPS * exp(p["energy_sd_bps"] / BPS * shock(c, step, "energy", p["energy_persistence_bps"]))))


def surcharge(c, step, f):
    """Cents by which a quote moves at once with the price of energy: the declared share of the
    change, beyond trend, in the cost of the energy embodied in the product (one unit for each
    stage of production it has gone through)."""
    p = policy(c)
    share = get(c, "energy_surcharge_bps")
    if p is None or share is None:
        return 0
    now = _indexed(c, p["energy_cents_per_unit"], step + 1, False)
    gap = now * energy_bps(c, step + 1) // BPS - now * energy_bps(c, step) // BPS
    return (f // c.firms_per_sector + 1) * gap * share // BPS


def import_cost(c, step):
    """Cents of imports per unit of output."""
    p = policy(c)
    if p is None:
        return 0
    return (_indexed(c, p["other_cents_per_unit"], step, False)
            + _indexed(c, p["energy_cents_per_unit"], step, False) * energy_bps(c, step) // BPS)


def demand_bps(c, step):
    p = policy(c)
    declared = on_path(p.get("demand_path"), step)
    if declared is not None:
        return declared
    return max(0, BPS + round(p["demand_sd_bps"] * shock(c, step, "demand", p["demand_persistence_bps"])))


def spending(c, step, deposit):
    p = policy(c)
    plan = _indexed(c, p["export_budget_cents"], step, True) * demand_bps(c, step) // BPS
    # Spending comes after this quarter's import payments have arrived.
    normal = _indexed(c, p["opening_cents"] + p["export_budget_cents"], step, True)
    spare = deposit - normal
    return max(0, min(deposit, plan + spare * p["recycling_bps"] // BPS))


def credit_spread(c, step):
    """Extra bps on every lending quote this quarter (may be negative)."""
    p = get(c, "credit_spread")
    if p is not None and (declared := on_path(p.get("path"), step)) is not None:
        return declared
    return 0 if p is None else round(p["sd_bps"] * shock(c, step, "credit", p["persistence_bps"]))


def account(state_or_book):
    """Opening or closing external deposit as a one-element or empty tuple."""
    n = getattr(state_or_book, "foreign_cash", None)
    return () if n is None else (int(n),)


def sell_abroad(s, c, reserved, sold, revenue, cogs):
    """Spend this quarter's foreign budget on final goods at posted prices."""
    from civitas.macro_closure import rank_sellers, stock_weights
    nf = c.firms_per_sector
    k = len(c.sectors) - 1
    sellers = [f for f in range(k * nf, k * nf + nf) if s.firm_active[f]]
    budget = spending(c, s.step, s.foreign_cash)
    row = dict(opening_cash=s.foreign_cash, budget=budget, paid=0, delivered=0, unfilled=0)
    if sellers and budget:
        near = stock_weights(c, s, sellers, reserved)
        free = {f: max(0, int(s.inventory[f]) - reserved.get(f, 0)) for f in sellers}
        order = (rank_sellers(c, s, sellers) or sorted(sellers, key=lambda f: (int(s.prices[f]), f)))
        for f in [f for f in order if f in near] + [f for f in order if f not in near]:
            price = int(s.prices[f])
            wanted = (budget - row["paid"]) // price
            left = sum(near.values())
            n = min(wanted, free[f])
            if f in near and left:
                n = min(n, -(-wanted * near[f] // left))
                near = {g: w for g, w in near.items() if g != f}
            n = min(n, s.deposit_bridge.payment_bound(s, "foreign", 0, "firm", f) // price)
            if n <= 0:
                continue
            value, stock = n * price, int(s.inventory[f])
            basis = int(s.firm_inventory_basis_cents[f]) * n // stock
            s.transfer("foreign", 0, "firm", f, value, "export_sale")
            s.inventory[f] -= n
            s.firm_inventory_basis_cents[f] -= basis
            add_at(sold, f, n)
            add_at(revenue, f, value)
            add_at(cogs, f, basis)
            add_at(s.cumulative_consumption, k, n)  # this stock counter covers all final sales, public ones too
            s.physical_events.append(dict(kind="export_sale", firm=f, units=n, basis_cents=basis, price_cents=value))
            row["paid"] += value
            row["delivered"] += n
        row["unfilled"] = (budget - row["paid"]) // min(int(s.prices[f]) for f in sellers)
    row["closing_cash"] = s.foreign_cash
    return row


def export_orders(s, c, row):
    from civitas.macro_closure import competitive
    if not row or not row["unfilled"]:
        return []
    k, nf = len(c.sectors) - 1, c.firms_per_sector
    sellers = [f for f in range(k * nf, k * nf + nf) if s.firm_active[f]]
    return [dict(source="export", near=competitive(c, s, sellers), buyer=None, sector=k,
                 requested=row["delivered"] + row["unfilled"], made=row["delivered"], units=row["unfilled"], sellers=sellers)]


def measurements(c, step, row, imports):
    energy = _indexed(c, policy(c)["energy_cents_per_unit"], step, False) * energy_bps(c, step) // BPS
    unit = import_cost(c, step)
    return dict(export_sales_cents=row["paid"], export_units=row["delivered"], import_payments_cents=imports,
                energy_import_cents=imports // unit * energy if unit else 0, energy_price_bps=energy_bps(c, step),
                foreign_demand_bps=demand_bps(c, step), foreign_deposit_cents=row["closing_cash"], export_order=row,
                foreign_import_unit_cents=unit)


def audit(c, s, period, opening_cash):
    """Replay the external account from executed payments and goods events."""
    m = period.metrics
    if policy(c) is None:
        if any(e["reason"] in ("export_sale", "import_payment") for e in period.transactions):
            raise AssertionError("foreign trade while the rule is off")
        return
    step, nf = s.step - 1, c.firms_per_sector
    cash, unit = opening_cash, import_cost(c, step)
    made, paid, before = Counter(), Counter(), None
    for e in period.physical_transactions:
        if e["kind"] == "manufacture":
            made[e["firm"]] += e["resource_units"]
    exported = 0
    for e in period.transactions:
        if e["reason"] == "import_payment":
            if before is not None:
                raise AssertionError("imports paid after exports")
            paid[e["source_id"]] += e["cents"]
            cash += e["cents"]
        elif e["reason"] == "export_sale":
            before = cash if before is None else before
            if e["destination_id"] // nf != len(c.sectors) - 1:
                raise AssertionError("only final goods are exported")
            exported += e["cents"]
    before = cash if before is None else before
    row = m["export_order"]
    if paid != Counter({f: n * unit for f, n in made.items() if n * unit}):
        raise AssertionError("import payments differ from output")
    if (row["opening_cash"], row["budget"], row["paid"]) != (before, spending(c, step, before), exported) or exported > row["budget"]:
        raise AssertionError("foreign spending differs from its rule")
    if before - exported != s.foreign_cash or row["closing_cash"] != s.foreign_cash:
        raise AssertionError("external deposit differs from trade flows")
