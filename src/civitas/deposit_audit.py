"""Cross-check authoritative double-entry events against independent engine traces.

The existing cash, legal contract, bank and historical-cost audits independently
replay those traces. This oracle binds their economics to the actual postings.
"""
from collections import defaultdict
from civitas.monetary_ledger import claim, allowance


def require(ok,message):
    if not ok:raise AssertionError(message)


def audit_monetary_period(opening,book,closing,period,start):
    bridge=closing.deposit_bridge
    events=period.monetary_transactions
    require(events==bridge.event_slice(start),"monetary period suffix differs")
    deposit_ids={}
    for kind,n in (("household",len(opening.household)),("savings",len(opening.savings)),
                   ("firm",len(opening.firm)),("government",1)):
        for idx in range(n):
            deposit_ids[kind,idx]=f"{kind}:{bridge.firm_ids[idx] if kind=='firm' else idx}"
    deposit_accounts={claim(ident,"asset"):key for key,ident in deposit_ids.items()}
    loan_accounts={}
    for row in bridge.ledger.positions():
        if row["kind"]=="loan":
            lid=int(row["id"].split(":")[1])
            for component in ("principal","interest"):
                loan_accounts[claim(row["id"],"asset",component)]=(lid,component)
    reserve_accounts={}
    if book.deposit_banks is not None:
        reserve_accounts={claim('reserve:'+b,'asset'):b for b in book.deposit_banks}
    expected_pay=[]
    for tx in period.transactions:
        reason=tx["reason"];cents=tx["cents"];delta={}
        for side,sign in (("source",-1),("destination",1)):
            kind=tx[side]
            if kind=="bank":continue
            account=claim(deposit_ids[kind,tx[side+"_id"]],"asset")
            delta[account]=delta.get(account,0)+sign*cents
        expected_pay.append((reason,{a:v for a,v in delta.items() if v}))
    expected_fin=[]
    kinds={"originate":("loan_origination","principal",1),
           "principal_payment":("principal_repayment","principal",-1),
           "interest_payment":("interest_payment","interest",-1),
           "interest_accrual":("interest_accrual","interest",1),
           "principal_default":("loan_writeoff","principal",-1),
           "interest_default":("loan_writeoff","interest",-1)}
    for row in period.financial_transactions:
        if row["kind"] in kinds and row["cents"]:
            kind,component,sign=kinds[row["kind"]]
            expected_fin.append((kind,row["contract_id"],component,sign*row["cents"]))
    expected_provision=[(e["contract_id"],e["previous_minor"]-e["target_minor"])
                        for e in period.bank_transactions if e["kind"]=="loan_provision"]
    actual_pay=[];actual_fin=[];actual_provision=[];broad=0
    resolution_events={e["sequence"]:e for e in period.bank_transactions if e["kind"] in ("bank_resolution","funded_deposit_protection")}
    resolved=set()
    known={"deposit_payment","rtgs_payment","loan_origination","principal_repayment","interest_payment","interest_accrual","loan_writeoff","loan_provision","bank_resolution","funded_deposit_protection"}
    for i,e in enumerate(events):
        require(e["sequence"]==start+i and e["step"]==book.step and e["kind"] in known,
                "unexpected monetary event sequence, step or type")
        delta=defaultdict(int)
        for posting in e["postings"]:
            a=posting["account"];v=posting["delta"]
            require(not (a.endswith("|nonfinancial") or "opening-reserve" in a),"unexpected nonfinancial or single-bank reserve leg")
            delta[a]+=v
        deposit={a:v for a,v in delta.items() if a in deposit_accounts and v}
        reserves={a:v for a,v in delta.items() if a in reserve_accounts and v}
        expected_reserves={}
        if book.deposit_banks is not None and e["kind"] in ("deposit_payment","rtgs_payment","funded_deposit_protection"):
            count=len(book.deposit_banks)
            for a,v in deposit.items():
                k,idx=deposit_accounts[a]
                bank=f"bank:{0 if k=='government' else (idx+int(k=='savings' and book.cross_bank_savings))%count}"
                reserve=claim("reserve:"+bank,"asset")
                expected_reserves[reserve]=expected_reserves.get(reserve,0)+v
            expected_reserves={a:v for a,v in expected_reserves.items() if v}
        require(reserves==expected_reserves,"individual reserve postings disagree with deposit payment")
        if e["kind"] in {"deposit_payment","rtgs_payment","loan_origination","principal_repayment","interest_payment"}:
            reference=e["reference"]
            if e["kind"]=="rtgs_payment":
                require(book.cross_bank_savings and reference.startswith("rtgs:"),"unexpected queued payment")
                order=bridge.network.order(reference[5:])
                reference=order.reference
                require(reference=="savings_deposit","unexpected queued transfer classification")
            actual_pay.append((reference,deposit))
        elif e["kind"] in ("bank_resolution","funded_deposit_protection"):
            from civitas.resolution_audit import deltas
            row=resolution_events.get(e["sequence"])
            require(row is not None and row["kind"]==e["kind"],"unmatched monetary resolution event")
            expected=defaultdict(int)
            for ident,n in deltas([row]):expected[claim(ident,"asset")]+=n
            require(deposit=={a:v for a,v in expected.items() if v},"resolution deposit postings differ")
            resolved.add(e["sequence"])
        else:require(not deposit,"noncash monetary event changed deposit")
        d=sum(v for a,v in deposit.items() if deposit_accounts[a][0]!="government")
        require(tuple(tuple(x) for x in e["money_delta"])==((("CIV",0,d),) if d else ()),
                "monetary event broad/base bridge differs")
        broad+=d
        changes=[(lid,component,v) for a,v in delta.items() if a in loan_accounts and v
                 for lid,component in (loan_accounts[a],)]
        if e["kind"] in {"loan_origination","principal_repayment","interest_payment","interest_accrual","loan_writeoff"}:
            require(len(changes)==1,"financial event needs one exact principal/interest leg")
            lid,component,v=changes[0];actual_fin.append((e["kind"],lid,component,v))
        else:require(not changes,"non-loan event modified financial claim")
        if e["kind"]=="loan_provision":
            changes=[(int(a.split("|")[1].split(":")[1]),v) for a,v in delta.items()
                     if a.endswith("|allowance|contra_asset") and v]
            require(len(changes)==1,"provision requires one exact allowance leg")
            actual_provision.extend(changes)
    require(resolved==set(resolution_events),"resolution journal event missing")
    require(actual_pay==expected_pay,"deposit payment postings disagree with engine transfers")
    require(actual_fin==expected_fin,"loan journal postings disagree with contract events")
    require(actual_provision==expected_provision,"provision postings disagree with bank trace")
    old=sum(opening.household)+sum(opening.savings)+sum(opening.firm)
    require(old+broad==period.metrics["broad_money_cents"],"period monetary bridge disagrees")
