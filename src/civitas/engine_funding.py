"""Actual end-of-period funded interbank decision and servicing contract.

No central-bank facility; all funding uses separately owned reserve assets.
Preserve existing firm loan scheduling; the funding registry stores only
fractional interest carry and last accrued step, not a second balance store.
"""
from civitas.bank_resolution import funding_offer,fund_interbank,accrue_funding,repay_funding
from civitas.monetary_ledger import bounded


def initial_state():
    return {"next_id":0,"schedule":{}}


def book(bridge):
    if bridge.funding_state is None:return None
    data=bridge.funding_state
    rows={}
    for r in bridge.ledger.positions():
        if r["kind"]=="loan" and r["id"].startswith("funding:") and r["status"]=="open":
            rows[r["id"]]={"lender":r["creditor"],"borrower":r["debtor"],
                           "principal":r["principal_minor"],"interest":r["interest_minor"],
                           "rate":r["rate_bps"],"opened":r["opened_step"],"maturity":r["maturity_step"],
                           **data["schedule"][r["id"]]}
    return {"next_id":data["next_id"],"contracts":rows}


def net_book(contracts,bank):
    return {"interbank_assets":sum(x["principal"] for x in contracts.values() if x["lender"]==bank),
            "interbank_liabilities":sum(x["principal"] for x in contracts.values() if x["borrower"]==bank),
            "interbank_interest_assets":sum(x["interest"] for x in contracts.values() if x["lender"]==bank),
            "interbank_interest_liabilities":sum(x["interest"] for x in contracts.values() if x["borrower"]==bank)}


def net_value(row):
    return row["interbank_assets"]+row["interbank_interest_assets"]-row["interbank_liabilities"]-row["interbank_interest_liabilities"]


def validate(bridge,state):
    rows=[r for r in bridge.ledger.positions() if r["kind"]=="loan" and r["id"].startswith("funding:")]
    if bridge.funding_state is None:
        if rows:raise ValueError("funding instruments in disabled regime")
        return 0
    data=bridge.funding_state
    if type(data) is not dict or set(data)!={"next_id","schedule"} or type(data["schedule"]) is not dict:
        raise ValueError("invalid funding schedule")
    n=bounded(data["next_id"],"funding counter")
    if len(rows)!=n or {r["id"] for r in rows}!={f"funding:{i}" for i in range(n)}:
        raise ValueError("funding instrument registry mismatch")
    active={r["id"] for r in rows if r["status"]=="open"}
    if active!=set(data["schedule"]):raise ValueError("funding schedule registry mismatch")
    for r in rows:
        if (r["creditor"] not in bridge.network.banks or r["debtor"] not in bridge.network.banks
                or r["provenance"]!="interbank_funding" or r["allowance_minor"]):
            raise ValueError("unexpected interbank funding contract")
        if r["id"] in active:
            d=data["schedule"][r["id"]]
            if type(d) is not dict or set(d)!={"carry","last_step"}:raise ValueError("invalid funding carry")
            bounded(d["carry"],"funding interest carry",0,9999)
            bounded(d["last_step"],"funding last accrual",r["opened_step"],state.step)
            if d["last_step"] not in (state.step-1,state.step):raise ValueError("stale funding accrual")
    return n


def period(bridge,state,policy):
    net=bridge.network;ledger=bridge.ledger;data=bridge.funding_state
    if data is None or net is None:raise ValueError("funding disabled")
    schedule=data["schedule"]
    def record(kind,**extra):state.bank_events.append({"kind":kind,**extra})
    for ident,row in sorted(book(bridge)["contracts"].items()):
        if state.step<=row["opened"] or row["last_step"]!=state.step-1:
            raise ValueError("funding service must advance exactly one period")
        amount,carry=divmod(row["principal"]*row["rate"]+row["carry"],10000)
        seq=None
        if amount:seq=accrue_funding(net,ident,amount,step=state.step).sequence
        schedule[ident]={"carry":carry,"last_step":state.step}
        record("funding_accrual",id=ident,cents=amount,carry=carry,sequence=seq)
        claim=ledger.position(ident);borrower=claim["debtor"]
        paid=min(claim["interest_minor"],net.reserve_balances()[borrower])
        if paid:
            ev=repay_funding(net,ident,paid,component="interest",step=state.step)
            record("funding_payment",id=ident,component="interest",cents=paid,sequence=ev.sequence)
        claim=ledger.position(ident)
        if state.step>=claim["maturity_step"] and not claim["interest_minor"]:
            paid=min(claim["principal_minor"],net.reserve_balances()[borrower])
            if paid:
                ev=repay_funding(net,ident,paid,component="principal",step=state.step)
                record("funding_payment",id=ident,component="principal",cents=paid,sequence=ev.sequence)
                if ledger.position(ident)["status"]=="closed":del schedule[ident]
    pending={b:0 for b in net.banks}
    for o in net.pending():pending[ledger.position(o.source)["debtor"]]+=o.amount
    def liquidity(b):
        row=bridge.bank_books()[b];p=net.policies[b]
        target=(row["deposits"]*p.reserve_bps+9999)//10000+p.reserve_buffer_minor+pending[b]
        return row["reserves"]-target
    # Freeze lender/borrower classes before new grants. No lending of borrowed
    # reserves or cyclic new funding within a clearing phase.
    surplus=[b for b in sorted(net.banks) if liquidity(b)>0]
    shortage=[b for b in sorted(net.banks) if liquidity(b)<0]
    for borrower in shortage:
        for lender in surplus:
            outstanding=sum(r["principal"] for r in book(bridge)["contracts"].values() if r["borrower"]==borrower)
            request=min(max(0,-liquidity(borrower)),max(0,policy["max_outstanding_minor"]-outstanding),
                        max(0,liquidity(lender)))
            if not request:continue
            granted=funding_offer(net,lender,borrower,request)
            if not granted:continue
            ident=f"funding:{data['next_id']}"
            maturity=state.step+policy["term_periods"]
            event=fund_interbank(net,ident,lender,borrower,granted,rate_bps=policy["rate_bps"],
                                  maturity_step=maturity,step=state.step)
            data["next_id"]+=1;schedule[ident]={"carry":0,"last_step":state.step}
            record("funding_open",id=ident,lender=lender,borrower=borrower,cents=granted,
                   maturity=maturity,rate=policy["rate_bps"],sequence=event.sequence)


def observations(bridge,step,events):
    data=book(bridge)
    return {"bank_interbank_principal_cents":sum(x["principal"] for x in data["contracts"].values()),
            "bank_interbank_interest_cents":sum(x["interest"] for x in data["contracts"].values()),
            "bank_interbank_delinquent_principal_cents":sum(x["principal"] for x in data["contracts"].values() if step>=x["maturity"]),
            "bank_interbank_funding_cents":sum(e["cents"] for e in events if e["kind"]=="funding_open"),
            "bank_interbank_repayment_cents":sum(e["cents"] for e in events if e["kind"]=="funding_payment"),
            "bank_interbank_interest_accrued_cents":sum(e["cents"] for e in events if e["kind"]=="funding_accrual"),
            "bank_interbank_writeoffs_cents":sum(sum(e["junior_debt"].values()) for e in events if e["kind"]=="bank_resolution")}
