"""Independent contract-level priority and funded salvage replay.

Runs after the ordinary cash, physical, book and legal-identity audits.
No production, settlement, salvage or State mutation helper is called.
"""
from fractions import Fraction


class ClaimsAuditError(AssertionError):
    """The legal claims or liquidation policy does not replay."""


def capture_contracts(state):
    return tuple((l.lender_household, l.borrower_firm, l.outstanding_cents,
                  l.opened_step, l.borrower_legal_id) for l in state.loans)


def _require(condition, message):
    if not condition:
        raise ClaimsAuditError(message)


def _allocation(claims, budget):
    """Independent rational entitlement oracle; stable original contract order."""
    remaining = budget
    award = [0] * len(claims)
    for age in sorted({c[3] for c in claims}):
        tier = [i for i, c in enumerate(claims) if c[3] == age]
        total = sum(claims[i][2] for i in tier)
        pot = min(remaining, total)
        exact = {i: Fraction(pot * claims[i][2], total) for i in tier}
        for i in tier:
            award[i] = int(exact[i])
        order = sorted(tier, key=lambda i: (award[i] - exact[i], claims[i][0], i))
        for i in order[:pot - sum(award[i] for i in tier)]:
            award[i] += 1
        remaining -= pot
    return award


def audit_claims_period(book, opening_contracts, closing, period, scenario):
    """Replay all claims, priority payments, funded bids and liquidation exits."""
    c = scenario
    _require(closing.trace_enabled and period.firm_period_ids is not None,
             "priority replay requires complete legal and transaction traces")
    cash = list(book.firm_cash)
    inv, ib = list(book.inventory_units), list(book.firm_inventory_basis)
    cap, cb = list(book.capital_units), list(book.firm_capital_basis)
    prices = list(book.prices)
    active = [x is not None for x in period.firm_period_ids]
    owners = list(book.owners)
    contracts = [list(x) for x in opening_contracts]
    transfers, noncash, physical = period.transactions, [], []
    cursor = 0

    def apply(tx):
        if tx["source"] == "firm":
            cash[tx["source_id"]] -= tx["cents"]
        if tx["destination"] == "firm":
            cash[tx["destination_id"]] += tx["cents"]

    def expect(src, sid, dst, did, amount, reason):
        nonlocal cursor
        if not amount:
            return
        expected = dict(source=src, source_id=sid, destination=dst,
                        destination_id=did, cents=amount, reason=reason)
        _require(cursor < len(transfers) and transfers[cursor] == expected,
                 f"priority or liquidation payment differs: {expected}")
        apply(expected)
        cursor += 1

    def settle(group, budget, extinguish):
        losses = 0
        for claim, paid in zip(group, _allocation(group, budget), strict=True):
            h, f = claim[:2]
            expect("firm", f, "savings", h, paid, "loan_repayment")
            claim[2] -= paid
            if extinguish and claim[2]:
                losses += claim[2]
                noncash.append(dict(reason="loan_default_noncash", lender_household=h,
                                    borrower_firm=f, cents=claim[2]))
                claim[2] = 0
        return losses

    for event in period.firm_identity_transactions:
        if event["kind"] == "identity_open":
            r = event["record"]
            f = r["slot"]
            owners[f] = tuple(r["owners"])
            if r["origin"] == "incorporation":
                prices[f] = c.sectors[f // c.firms_per_sector].price_cents
    while cursor < len(transfers) and transfers[cursor]["reason"] == "firm_capital_contribution":
        apply(transfers[cursor])
        cursor += 1

    due = gap = maturity_losses = liquidation_losses = 0
    if c.credit_enabled:
        for f in range(len(cash)):
            mature = [x for x in contracts if x[1] == f and book.step - x[3] >= c.credit_term_periods]
            current = [x for x in contracts if x[1] == f and book.step - x[3] < c.credit_term_periods]
            principal = sum(x[2] for x in mature)
            due += principal
            gap += max(0, principal - cash[f])
            maturity_losses += settle(mature, cash[f], True)
            budget = int(Fraction(str(c.credit_repayment_fraction)) *
                         max(0, cash[f] - c.credit_firm_cash_reserve_cents))
            settle(current, budget, False)
    contracts = [x for x in contracts if x[2]]
    liquidation_reasons = {"loan_repayment", "firm_salvage_inventory", "firm_salvage_capital",
                           "firm_liquidation_distribution", "firm_liquidation_escheat"}
    while cursor < len(transfers) and transfers[cursor]["reason"] not in liquidation_reasons:
        tx = transfers[cursor]
        apply(tx)
        if tx["reason"] == "loan_origination":
            f = tx["destination_id"]
            contracts.append([tx["source_id"], f, tx["cents"], book.step,
                              period.firm_period_ids[f]])
        cursor += 1

    logistics=None
    if book.logistics is not None:
        from civitas.logistics_audit import Replay,KINDS
        logistics=Replay(book.logistics,c,book.step,period)
        logistics.closing_slots={e['firm'] for e in period.lifecycle_transactions if e['kind']=='firm_liquidation'}
    for e in period.physical_transactions:
        k = e["kind"]
        if logistics is not None and k in KINDS and k not in {'input_disposal','shipment_disposal'}:
            logistics.apply(e)
        if k.startswith("salvage_") or k == "firm_liquidation":
            physical.append(e)
        elif k in ("input_dispatch","intermediate_use"):
            inv[e["supplier"]]-=e["units"]
            ib[e["supplier"]]-=e["seller_basis_cents"]
        elif k == "manufacture":
            inv[e["firm"]] += e["units"]
            ib[e["firm"]] += e["basis_cents"]
        elif k == "consumer_sale":
            inv[e["firm"]] -= e["units"]
            ib[e["firm"]] -= e["basis_cents"]
        elif k == "depreciate":
            cap[e["firm"]] -= e["units"]
            cb[e["firm"]] -= e["basis_cents"]
        elif k == "convert_capital":
            inv[e["supplier"]] -= e["units"]
            ib[e["supplier"]] -= e["basis_cents"]
            cap[e["buyer"]] += e["units"]
            cb[e["buyer"]] += e["capital_cost_cents"]
        elif logistics is not None and k in KINDS:
            pass
        elif book.environment is not None and k.startswith("environment_"):
            pass
        else:
            _require(k == "regenerate", "unknown pre-liquidation physical event")

    expected_physical, exits = [], []
    insolvent = exhausted = 0
    max_i64 = 2**63 - 1
    def debt(f):
        return sum(x[2] for x in contracts if x[1] == f)
    def equity(f):
        return cash[f] + ib[f] + cb[f] + (logistics.owned_basis(f) if logistics is not None else 0) - debt(f)
    for f in range(len(cash)):
        if not active[f]:
            continue
        bad = equity(f) < 0
        empty = cash[f] == inv[f] == cap[f] == 0 and (logistics is None or logistics.owned_basis(f)==0)
        if not (bad or empty):
            continue
        insolvent += int(bad)
        exhausted += int(empty and not bad)
        if c.firm_salvage_enabled:
            assets = [("inventory", inv, ib, prices[f])]
            if c.capital_enabled:
                quote = next(s.price_cents for s in c.sectors if s.name == c.capital_input_sector)
                assets.append(("capital", cap, cb, quote))
            for kind, stock, basis, quote in assets:
                price = quote * c.salvage_price_bps // 10000
                if price == 0:
                    continue
                for buyer, is_active in enumerate(active):
                    if not is_active or buyer == f or equity(buyer) < 0:
                        continue
                    if kind == "inventory" and buyer // c.firms_per_sector != f // c.firms_per_sector:
                        continue
                    budget = max(0, cash[buyer] - c.salvage_buyer_cash_reserve_cents)
                    n = min(stock[f], c.salvage_max_units_per_buyer, budget // price,
                            max_i64-stock[buyer], (max_i64-basis[buyer])//price,
                            (max_i64-cash[f])//price)
                    if n <= 0:
                        continue
                    removed = basis[f] * n // stock[f]
                    paid = price * n
                    expect("firm", buyer, "firm", f, paid, "firm_salvage_"+kind)
                    expected_physical.append(dict(kind="salvage_"+kind, seller=f, buyer=buyer,
                        units=n, seller_basis_cents=removed, cash_cents=paid))
                    stock[f] -= n
                    stock[buyer] += n
                    basis[f] -= removed
                    basis[buyer] += paid
        if logistics is not None:
            for e in period.physical_transactions:
                if e['kind'] in {'input_disposal','shipment_disposal'} and e['buyer']==f:logistics.apply(e)
            _require(logistics.owned_basis(f)==0,'closed estate retains input assets')
        liquidation_losses += settle([x for x in contracts if x[1] == f], cash[f], True)
        contracts = [x for x in contracts if x[2]]
        if inv[f] or cap[f]:
            expected_physical.append(dict(kind="firm_liquidation", firm=f,
                inventory_units=inv[f], capital_units=cap[f],
                inventory_basis_cents=ib[f], capital_basis_cents=cb[f]))
        exits.append(dict(kind="firm_liquidation", firm=f, inventory_units=inv[f],
                          capital_units=cap[f], asset_writeoff_cents=ib[f]+cb[f]))
        inv[f] = cap[f] = ib[f] = cb[f] = 0
        residue = cash[f]
        if owners[f]:
            q, r = divmod(residue, len(owners[f]))
            for i, h in enumerate(owners[f]):
                expect("firm", f, "household", h, q+int(i<r), "firm_liquidation_distribution")
        else:
            expect("firm", f, "government", 0, residue, "firm_liquidation_escheat")
        active[f] = False

    _require(cursor == len(transfers), "unconsumed priority/liquidation transfer")
    _require(noncash == period.noncash_transactions, "contract-specific writeoffs differ")
    _require(physical == expected_physical, "funded salvage bid or disposal sequence differs")
    _require(exits == [e for e in period.lifecycle_transactions if e["kind"] == "firm_liquidation"],
             "distress classification or liquidation order differs")
    _require(tuple(map(tuple, contracts)) == capture_contracts(closing), "closing contracts differ")
    for expected, observed in [(cash,closing.firm_cash),(inv,closing.inventory),
         (cap,closing.firm_capital),(ib,closing.firm_inventory_basis_cents),
         (cb,closing.firm_capital_basis_cents),(active,closing.firm_active)]:
        _require(expected == list(observed), "closing firm stock differs")
    for key, expected in {
        "matured_principal_due_cents":due, "maturity_liquidity_gap_cents":gap,
        "contractual_maturity_default_cents":maturity_losses,
        "liquidation_default_cents":liquidation_losses,
        "book_insolvency_closures":insolvent,"exhaustion_only_closures":exhausted,
    }.items():
        _require(period.metrics[key] == expected, f"independent {key} mismatch")
