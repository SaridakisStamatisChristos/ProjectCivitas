"""Independent contract-level priority and funded salvage replay.

Runs after the ordinary cash, physical, book and legal-identity audits.
No production, settlement, salvage or State mutation helper is called.
"""
from fractions import Fraction


class ClaimsAuditError(AssertionError):
    """The legal claims or liquidation policy does not replay."""


def capture_contracts(state):
    return tuple((l.lender_household, l.borrower_firm, l.outstanding_cents,
                  l.opened_step, l.borrower_legal_id)+((l.instrument_id,l.original_cents,l.term_periods,l.rate_bps,l.interest_cents,l.interest_remainder,l.last_accrual_step) if state.next_loan_id is not None else ()) for l in state.loans)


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
    interest=book.next_loan_id is not None
    next_id=book.next_loan_id
    financial=[]
    bank=None
    if book.bank is not None:
        from civitas.bank_audit import Replay, DepositReplay, MultiDepositReplay
        cls=MultiDepositReplay if book.deposit_banks is not None else DepositReplay if book.deposit_mode else Replay
        bank=cls(book,c,closing.active_households())
        if isinstance(bank,MultiDepositReplay):bank.bind_firm_ids(period.firm_period_ids)
    quotes=None
    if c.market_rate_policy is not None:
        from civitas.market_rates import audit_rows
        quotes=audit_rows(book,c)
        _require(quotes==period.metrics.get("market_lending_quotes"),"opening lending quote differs")
    accrued=interest_paid=interest_lost=discarded=total_due=total_gap=0
    blocked_maturity=arrears=0
    households=list(book.household_cash);government=book.government_cash
    def service_capacity(f,amount):
        if not book.cross_bank_credit:return amount
        a,b=bank.bank_for('firm',f),bank.lender_for(f)
        return min(amount,bank.reserve[a],2**63-1-bank.reserve[b]) if a!=b else amount

    def record(x,kind,**extra):
        financial.append(dict(kind=kind,contract_id=x[5],lender_household=x[0],borrower_firm=x[1],borrower_legal_id=x[4],**extra))

    def apply(tx):
        nonlocal government
        if bank is not None:bank.apply(tx)
        for side,sign in (('source',-1),('destination',1)):
            if tx[side]=='household':households[tx[side+'_id']]+=sign*tx['cents']
            elif tx[side]=='government':government+=sign*tx['cents']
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

    def scheduled(x):
        return max(0,x[6]*min(max(0,book.step-x[3]),x[7])//x[7]-(x[6]-x[2]))

    def settle(group, budget, extinguish,stage="liquidation",scheduled_only=False):
        nonlocal interest_paid,interest_lost,discarded
        if interest:
            eligible=[];weights=[]
            for x in group:
                w=x[9]+(scheduled(x) if scheduled_only else x[2])
                if w:
                    eligible.append(x);weights.append([x[0],x[1],w,x[3]])
            losses=0
            if eligible and book.cross_bank_credit:
                intended=min(budget,sum(x[2] for x in weights))
                possible=service_capacity(eligible[0][1],intended)
                _require(not extinguish or possible==intended,'creditor settlement blocked but claim extinguished')
                budget=possible
            for x,paid in zip(eligible,_allocation(weights,budget),strict=True):
                h,f=x[:2]
                ip=min(x[9],paid);pp=paid-ip
                if ip:
                    expect("firm",f,"bank" if h==-1 else "savings",0 if h==-1 else h,ip,"bank_interest_payment" if h==-1 else "loan_interest_payment")
                    x[9]-=ip;interest_paid+=ip;record(x,"interest_payment",cents=ip,stage=stage)
                if pp:
                    expect("firm",f,"bank" if h==-1 else "savings",0 if h==-1 else h,pp,"bank_loan_repayment" if h==-1 else "loan_repayment")
                    x[2]-=pp;record(x,"principal_payment",cents=pp,stage=stage)
                    if book.deposit_mode:bank.principal_reduced(x,pp)
                if extinguish:
                    if x[9]:
                        interest_lost+=x[9];record(x,"interest_default",cents=x[9],stage=stage);x[9]=0
                    if x[2]:
                        losses+=x[2];noncash.append(dict(reason="loan_default_noncash",lender_household=h,borrower_firm=f,cents=x[2]))
                        record(x,"principal_default",cents=x[2],stage=stage)
                        loss=x[2];x[2]=0
                        if book.deposit_mode:bank.principal_reduced(x,loss,default=True)
                if not x[2]:
                    _require(not x[9],"interest retained after close")
                    discarded+=x[10];record(x,"close",remainder=x[10],stage=stage);x[10]=0
            return losses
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
            if r["origin"] == "incorporation" or book.deposit_mode:
                from civitas.macro_closure import entry_price
                prices[f] = entry_price(c,prices,f)
    while cursor<len(transfers) and transfers[cursor]["reason"] in ("fiscal_bond_issue","fiscal_coupon_payment","fiscal_principal_payment"):
        apply(transfers[cursor]);cursor+=1
    while cursor < len(transfers) and transfers[cursor]["reason"] == "firm_capital_contribution":
        apply(transfers[cursor])
        cursor += 1

    if bank is not None:bank.start(expect)
    due = gap = maturity_losses = liquidation_losses = 0
    orders={r["legal_id"]:r for r in c.refinancing_orders or [] if r["step"]==book.step}
    refinancing=[]
    if interest:
        for x in contracts:
            if book.step<=x[3]:continue
            exact=Fraction(x[2]*x[8]+x[10],10000)
            n=int(exact);remainder=int((exact-n)*10000)
            x[9]+=n;x[10]=remainder;x[11]=book.step;accrued+=n
            record(x,"interest_accrual",cents=n,remainder=remainder)
    if c.credit_enabled:
        for f in range(len(cash)):
            mature = [x for x in contracts if x[1] == f and book.step - x[3] >= (x[7] if interest else c.credit_term_periods)]
            current = [x for x in contracts if x[1] == f and book.step - x[3] < (x[7] if interest else c.credit_term_periods)]
            principal = sum(x[2] for x in mature)
            due += principal
            if interest:
                total=principal+sum(x[9] for x in mature)
                legal=period.firm_period_ids[f]
                live=any(x[1]==f for x in contracts)
                order=orders.pop(legal,None) if live else None
                if order is not None:
                    lender=bank.lender_for(f) if book.deposit_banks is not None else 'bank'
                    rate=c.credit_rate_at(book.step) if quotes is None else quotes[lender]['rate_bps']
                    short=max(0,total-cash[f]);max_i64=2**63-1
                    row=dict(legal_id=legal,firm=f,lender=lender,due_cents=total,shortfall_cents=short,rate_bps=rate,
                             term_periods=order['term_periods'],principal_cents=0,retired_contracts=[],new_contract=None)
                    if lender!=order['lender']:reason='lender_mismatch'
                    elif not short:reason='no_mature_shortfall'
                    elif short>order['max_principal_cents'] or rate>order['max_rate_bps']:reason='authorization_limit'
                    elif short>min(bank.capacity(contracts,f),max(0,c.credit_max_principal_per_firm_cents-sum(x[2] for x in contracts if x[1]==f))):reason='credit_capacity'
                    elif total>max_i64:reason='numeric_limit'
                    elif book.cross_bank_credit and (lambda a,b,r: total>r[a]+short or r[a]+short>max_i64 or r[b]-short+total>max_i64)(bank.bank_for('firm',f),lender,bank.reserve):reason='settlement_capacity'
                    else:
                        expect('bank',0,'firm',f,short,'bank_loan_origination')
                        x=[-1,f,short,book.step,legal,next_id,short,order['term_periods'],rate,0,0,book.step]
                        row.update(principal_cents=short,new_contract=next_id,retired_contracts=[m[5] for m in mature])
                        next_id+=1;contracts.append(x)
                        record(x,'originate',cents=short,rate_bps=rate,term_periods=x[7],opened_step=book.step,purpose='refinancing')
                        reason='funded'
                    row['status']=reason;refinancing.append(row)
                total_due+=total;total_gap+=max(0,total-cash[f])
                payable=min(total,cash[f]);possible=service_capacity(f,payable)
                if possible<payable:
                    settle(mature,possible,False,stage='maturity')
                    blocked_maturity+=payable-possible;arrears+=total-possible
                    continue
                loss=settle(mature,cash[f],True,stage='maturity');gap+=loss;maturity_losses+=loss
            else:
                gap += max(0, principal - cash[f])
                maturity_losses += settle(mature, cash[f], True)
            budget = int(Fraction(str(c.credit_repayment_fraction)) *
                         max(0, cash[f] - c.credit_firm_cash_reserve_cents))
            if interest:
                before=cash[f];settle(current,budget,False,stage='scheduled',scheduled_only=True)
                from civitas.macro_closure import get as closure_rule
                settle([x for x in current if x[2]],0 if closure_rule(c,'no_prepayment') else budget-(before-cash[f]),False,stage='prepayment')
            else:settle(current, budget, False)
    for legal in sorted(orders):refinancing.append(dict(legal_id=legal,status="no_live_claim",principal_cents=0))
    _require(period.metrics.get("refinancing_decisions",[])==refinancing,"refinancing authorization or outcome differs")
    contracts = [x for x in contracts if x[2]]
    if bank is not None:bank.resolve(contracts,'service')
    from civitas.macro_closure import get as closure_rule, opening_tranches
    opening_terms = {}  # staggered genesis loans come first in the period, in declared order
    if book.step == 0 and closure_rule(c, "opening_credit"):
        for f in range(len(period.firm_period_ids)):
            n = closure_rule(c, "opening_credit")["loan_cents_by_sector"][f // c.firms_per_sector]
            opening_terms[f] = opening_tranches(c, n) if n else []
    liquidation_reasons = {"loan_repayment","loan_interest_payment","bank_loan_repayment","bank_interest_payment","bank_distribution", "firm_salvage_inventory", "firm_salvage_capital",
                           "firm_liquidation_distribution", "firm_liquidation_escheat","equity_primary_subscription","equity_secondary_trade"}
    while cursor < len(transfers) and transfers[cursor]["reason"] not in liquidation_reasons:
        tx = transfers[cursor]
        if tx["reason"]=="bank_loan_origination":
            _require(bank is not None,"bank missing")
            capacity=bank.capacity(contracts,tx["destination_id"]) if book.deposit_mode else bank.capacity(contracts)
            _require(tx["cents"]<=capacity,"bank loan exceeds reserve/capital limit")
            if book.deposit_mode:
                existing=sum(x[2] for x in contracts if x[1]==tx["destination_id"])
                _require(existing+tx["cents"]<=c.credit_max_principal_per_firm_cents,"deposit borrower limit exceeded")
        apply(tx)
        if tx["reason"] in ("loan_origination","bank_loan_origination"):
            f = tx["destination_id"]
            x=[-1 if tx["reason"]=="bank_loan_origination" else tx["source_id"], f, tx["cents"], book.step,period.firm_period_ids[f]]
            if interest:
                term = c.credit_term_periods
                if opening_terms.get(f):
                    term, declared = opening_terms[f].pop(0)
                    _require(declared == tx["cents"], "opening loan differs from the declared schedule")
                x.extend([next_id,tx["cents"],term,(c.credit_rate_shock_bps if c.credit_rate_shock_step is not None and book.step>=c.credit_rate_shock_step else c.credit_interest_bps),0,0,book.step])
                if quotes is not None:
                    x[8]=quotes[bank.lender_for(f) if book.deposit_banks is not None else "bank"]["rate_bps"]
                next_id+=1;record(x,"originate",cents=x[2],rate_bps=x[8],term_periods=x[7],opened_step=x[3])
            contracts.append(x)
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
        elif k in ("consumer_sale","public_purchase","export_sale"):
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

    expected_physical, exits, blocked = [], [], []
    insolvent = exhausted = overdue = 0
    from civitas.macro_closure import illiquid
    max_i64 = 2**63 - 1
    def debt(f):
        return sum(x[2]+(x[9] if interest else 0) for x in contracts if x[1] == f)
    def equity(f):
        return cash[f] + ib[f] + cb[f] + (logistics.owned_basis(f) if logistics is not None else 0) - debt(f)
    for f in range(len(cash)):
        if not active[f]:
            continue
        bad = equity(f) < 0
        empty = cash[f] == inv[f] == cap[f] == 0 and (logistics is None or logistics.owned_basis(f)==0)
        late = interest and illiquid(c, [(x[2], x[8], x[9]) for x in contracts if x[1] == f])
        late = late or any(r['firm'] == f and r['ruined'] for r in period.metrics.get('accident_claims', []))
        if not (bad or empty or late):
            continue
        if c.firm_salvage_enabled:
            from civitas.macro_closure import estate_budget, estate_share
            assets = [("inventory", inv, ib, prices[f])]
            if c.capital_enabled:
                quote = next(s.price_cents for s in c.sectors if s.name == c.capital_input_sector)
                from civitas.macro_closure import plant_price
                assets.append(("capital", cap, cb, plant_price(c, book.step, quote)))
            for kind, stock, basis, quote in assets:
                price = quote * c.salvage_price_bps // 10000
                if price == 0:
                    continue
                for buyer, is_active in enumerate(active):
                    if not is_active or buyer == f or equity(buyer) < 0:
                        continue
                    if kind == "inventory" and buyer // c.firms_per_sector != f // c.firms_per_sector:
                        continue
                    budget = max(0, estate_budget(c, cash[buyer]) - c.salvage_buyer_cash_reserve_cents)
                    if book.deposit_banks is not None:
                        a,b=bank.bank_for('firm',buyer),bank.bank_for('firm',f)
                        if a!=b:budget=min(budget,bank.reserve[a],max_i64-bank.reserve[b])
                    n = min(stock[f], estate_share(c, active, f, buyer, stock[f]), budget // price,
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
        if book.deposit_banks is not None:
            local=bank.bank_for('firm',f);lender=bank.lender_for(f);reserve=dict(bank.reserve)
            owed=min(cash[f],debt(f));issue=None
            if local!=lender:
                available=min(reserve[local],max_i64-reserve[lender])
                if available<owed:issue=('creditor_reserves',owed,available)
                else:reserve[local]-=owed;reserve[lender]+=owed
            if issue is None:
                residue=cash[f]-owed
                q,r=divmod(residue,len(owners[f])) if owners[f] else (residue,0)
                recipients=[('household',h,q+int(i<r)) for i,h in enumerate(owners[f])] if owners[f] else [('government',0,residue)]
                for kind,h,n in recipients:
                    dst=bank.bank_for(kind,h);available=max_i64-(households[h] if kind=='household' else government)
                    if dst!=local:available=min(available,reserve[local],max_i64-reserve[dst])
                    if n>available:issue=('residual_settlement',n,available);break
                    if dst!=local:reserve[local]-=n;reserve[dst]+=n
            if issue is not None:
                reason,required,available=issue
                blocked.append(dict(firm=f,legal_id=period.firm_period_ids[f],reason=reason,required=required,available=available))
                continue
        insolvent += int(bad)
        exhausted += int(empty and not bad)
        overdue += int(late and not bad and not empty)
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

    while cursor < len(transfers) and transfers[cursor]["reason"] in ("equity_primary_subscription","equity_secondary_trade"):
        apply(transfers[cursor]);cursor+=1
    if bank is not None:
        bank.finish(contracts,expect,closing,period)
        if c.deposit_resolution is not None:
            from civitas.resolution_audit import deltas
            for ident,delta in deltas(period.bank_transactions):
                k,i=ident.split(":")
                if k=="firm":cash[period.firm_period_ids.index(int(i))]+=delta
    else:_require(not period.bank_transactions,'unexpected bank event')
    if interest:
        _require(financial==period.financial_transactions,'instrument event stream differs')
        _require(next_id==closing.next_loan_id,'loan counter differs')
        stock=sum(x[9] for x in contracts)
        for key,value in {'interest_accrued_cents':accrued,'interest_paid_cents':interest_paid,
            'interest_defaulted_cents':interest_lost,'interest_remainder_discarded_10000th_cents':discarded,
            'household_interest_assets_cents':sum(x[9] for x in contracts if x[0]>=0),'firm_interest_liabilities_cents':stock,'interest_discrepancy_cents':0,
            'delinquent_principal_cents':sum(scheduled(x) for x in contracts),'matured_total_due_cents':total_due,
            'maturity_total_liquidity_gap_cents':total_gap,'base_money_cents':closing.total_money(),
            'broad_money_cents':(bank.deposits-closing.gov_cash-(closing.foreign_cash or 0)+sum(closing.deposit_bridge.household_notes(len(book.household_cash))) if book.deposit_mode else closing.total_money()-closing.gov_cash-(bank.data['reserves']-sum(bank.data['deposits']) if bank is not None else 0))}.items():
            _require(period.metrics.get(key)==value,'interest metric differs: '+key)
    else:_require(not period.financial_transactions,'unexpected financial event')
    _require(period.metrics.get('firm_liquidation_blocked',[])==blocked,'blocked estate settlement differs')
    _require(period.metrics.get('maturity_settlement_blocked_cents',0)==blocked_maturity and period.metrics.get('maturity_arrears_cents',0)==arrears,'maturity settlement arrears differ')
    if 'bankruptcy_job_losses' in period.metrics:
        _require(period.metrics['bankruptcy_job_losses']==sum(int((closing.last_employment==e['firm']).sum()) for e in exits),'bankruptcy job losses differ')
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
        **({"illiquidity_closures":overdue} if closure_rule(c,"arrears_limit_quarters") else {}),
    }.items():
        _require(period.metrics[key] == expected, f"independent {key} mismatch")
