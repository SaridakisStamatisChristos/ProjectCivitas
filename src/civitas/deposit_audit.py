"""Cross-check authoritative double-entry events against independent engine traces.

The existing cash, legal contract, bank and historical-cost audits independently
replay those traces. This oracle binds their economics to the actual postings.
"""
from collections import defaultdict
from civitas.monetary_ledger import claim, allowance, equity


def require(ok,message):
    if not ok:raise AssertionError(message)


def audit_monetary_period(opening,book,closing,period,start):
    bridge=closing.deposit_bridge
    events=period.monetary_transactions
    require(events==bridge.event_slice(start),"monetary period suffix differs")
    deposit_ids={}
    for kind,n in (("household",len(opening.household)),("savings",len(opening.savings)),
                   ("firm",len(opening.firm)),("government",1),("foreign",len(opening.foreign))):
        for idx in range(n):
            deposit_ids[kind,idx]=f"{kind}:{bridge.firm_ids[idx] if kind=='firm' else idx}"
    deposit_accounts={claim(ident,"asset"):key for key,ident in deposit_ids.items()}
    expected_enrollment=[e['record'] for e in period.firm_identity_transactions if e['kind']=='identity_open']
    seen_enrollment=[]
    loan_accounts={};funding_accounts={};funding_rows={};issuer_accounts={}
    for row in bridge.ledger.positions():
        if row["kind"]=="loan" and row["id"].startswith("funding:"):
            funding_rows[row["id"]]=row
            for component in ("principal","interest"):
                funding_accounts[claim(row["id"],"asset",component)]=(row["id"],component)
        elif row["kind"]=="loan" and row["id"].startswith("cbfacility:"):
            for component in ("principal","interest"):
                issuer_accounts[claim(row["id"],"asset",component)]=(row["id"],component)
        elif row["kind"]=="loan":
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
    funding_events={e["sequence"]:e for e in period.bank_transactions if e["kind"] in ("funding_open","funding_accrual","funding_payment") and e.get("sequence") is not None}
    funding_seen=set()
    known={"firm_entity_registration","deposit_interest_credit","deposit_payment","rtgs_payment","loan_origination","principal_repayment","interest_payment","interest_accrual","loan_writeoff","loan_provision","bank_resolution","funded_deposit_protection","interbank_funding","interbank_repayment"}
    issuer_settled=[r for r in period.metrics.get("central_bank_operations",[]) if r["status"]=="settled"]
    issuer_rows={r["sequence"]:r for r in issuer_settled}
    require(len(issuer_rows)==len(issuer_settled),"duplicate issuer event sequence")
    issuer_seen=set(); issuer_base=0; issuer_broad=0
    for i,e in enumerate(events):
        if e["sequence"] in issuer_rows:
            from civitas.central_bank_period import audit_postings
            require(book.household_notes and e["sequence"]==start+i and e["step"]==book.step,"unexpected issuer event")
            audit_postings(e,issuer_rows[e["sequence"]],book)
            issuer_seen.add(e["sequence"])
            issuer_base+=sum(v[1] for v in e["money_delta"])
            issuer_broad+=sum(v[2] for v in e["money_delta"])
            continue
        require(not issuer_seen,"ordinary event after final issuer settlement phase")
        require(e["sequence"]==start+i and e["step"]==book.step and e["kind"] in known,
                "unexpected monetary event sequence, step or type")
        if e['kind']=='firm_entity_registration':
            require(len(seen_enrollment)<len(expected_enrollment),'unexpected legal enrollment')
            r=expected_enrollment[len(seen_enrollment)];ident=f"firm:{r['firm_id']}"
            bank=f"bank:{r['slot']%len(book.deposit_banks)}" if book.deposit_banks is not None else 'bank'
            require(e['reference']==f"f:{r['firm_id']}" and len(e['opened'])==1 and e['opened'][0]['id']==ident
                    and e['opened'][0]['creditor']==e['reference'] and e['opened'][0]['debtor']==bank
                    and e['opened'][0]['opened_step']==r['opened_step'] and not e['postings'] and not e['closed'] and not e['money_delta'],
                    'legal enrollment does not match dated identity')
            seen_enrollment.append(r)
            continue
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
                bank=f"bank:{0 if k=='government' else count-1 if k=='foreign' else (idx+int(k=='savings' and book.cross_bank_savings))%count}"
                reserve=claim("reserve:"+bank,"asset")
                expected_reserves[reserve]=expected_reserves.get(reserve,0)+v
            expected_reserves={a:v for a,v in expected_reserves.items() if v}
        if book.cross_bank_credit and e["kind"] in ("loan_origination","principal_repayment","interest_payment"):
            require(len(deposit)==1,"remote credit needs one customer deposit leg")
            a,v=next(iter(deposit.items()));kind,idx=deposit_accounts[a]
            require(kind=="firm","remote credit borrower must be a firm")
            count=len(book.deposit_banks)
            local=f"bank:{idx%count}";remote=f"bank:{(idx+1)%count}"
            expected_reserves={claim("reserve:"+local,"asset"):v,claim("reserve:"+remote,"asset"):-v}
        f=funding_events.get(e["sequence"]);expected_funding={}
        if f is not None:
            row=funding_rows[f["id"]];n=f["cents"];kind=f["kind"]
            component="interest" if kind=="funding_accrual" else f.get("component","principal")
            expected_funding[(f["id"],component)]=-n if kind=="funding_payment" else n
            require(e["kind"]=={"funding_open":"interbank_funding","funding_accrual":"interest_accrual","funding_payment":"interbank_repayment"}[kind],"funding journal classification differs")
            if kind!="funding_accrual":
                sender,receiver=row["creditor"],row["debtor"]
                if kind=="funding_payment":sender,receiver=receiver,sender
                expected_reserves={claim("reserve:"+sender,"asset"):-n,claim("reserve:"+receiver,"asset"):n}
            require(not deposit,"interbank funding changed customer deposits")
            funding_seen.add(e["sequence"])
        elif e["kind"]=="bank_resolution":
            for ident,parts in resolution_events[e["sequence"]].get("funding_writeoffs",{}).items():
                for component,n in parts.items():
                    if n:expected_funding[(ident,component)]=-n
        actual_funding={funding_accounts[a]:v for a,v in delta.items() if a in funding_accounts and v}
        require(actual_funding==expected_funding,"funding principal/interest postings differ")
        expected_issuer={}
        if e["kind"]=="bank_resolution":
            for ident,parts in resolution_events[e["sequence"]].get("issuer_writeoffs",{}).items():
                for component,n in parts.items():
                    if n:expected_issuer[ident,component]=-n
        require({issuer_accounts[a]:v for a,v in delta.items() if a in issuer_accounts and v}==expected_issuer,
                "issuer resolution claim postings differ")
        require(reserves==expected_reserves,"individual reserve postings disagree with payment or funding")
        if e["kind"]=="deposit_interest_credit":
            require(len(deposit)==1,"deposit interest needs one customer claim")
            a,n=next(iter(deposit.items()));ident=a.split("|")[1];r=bridge.ledger.position(ident)
            require(n>0 and deposit_accounts[a][0] in ("household","savings"),"invalid deposit interest recipient")
            require(dict(delta)=={a:n,claim(ident,"liability"):-n,equity(r["creditor"],"CIV"):-n,equity(r["debtor"],"CIV"):n},"deposit interest equity legs differ")
            actual_pay.append((e["reference"],deposit))
        elif e["kind"] in {"deposit_payment","rtgs_payment","loan_origination","principal_repayment","interest_payment"}:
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
        d=sum(v for a,v in deposit.items() if deposit_accounts[a][0] not in ("government","foreign"))
        require(tuple(tuple(x) for x in e["money_delta"])==((("CIV",0,d),) if d else ()),
                "monetary event broad/base bridge differs")
        broad+=d
        changes=[(lid,component,v) for a,v in delta.items() if a in loan_accounts and v
                 for lid,component in (loan_accounts[a],)]
        if f is None and e["kind"] in {"loan_origination","principal_repayment","interest_payment","interest_accrual","loan_writeoff"}:
            require(len(changes)==1,"financial event needs one exact principal/interest leg")
            lid,component,v=changes[0];actual_fin.append((e["kind"],lid,component,v))
        else:require(not changes,"non-loan event modified financial claim")
        if e["kind"]=="loan_provision":
            changes=[(int(a.split("|")[1].split(":")[1]),v) for a,v in delta.items()
                     if a.endswith("|allowance|contra_asset") and v]
            require(len(changes)==1,"provision requires one exact allowance leg")
            actual_provision.extend(changes)
    require(seen_enrollment==expected_enrollment,'missing legal enrollment journal event')
    require(funding_seen==set(funding_events),"funding journal event missing")
    require(resolved==set(resolution_events),"resolution journal event missing")
    require(actual_pay==expected_pay,"deposit payment postings disagree with engine transfers")
    require(actual_fin==expected_fin,"loan journal postings disagree with contract events")
    require(actual_provision==expected_provision,"provision postings disagree with bank trace")
    require(issuer_seen==set(issuer_rows),"issuer journal event missing")
    require(opening.bank_reserves+sum(opening.household_notes)+issuer_base==period.metrics["base_money_cents"],"period issuer base bridge disagrees")
    old=sum(opening.household)+sum(opening.savings)+sum(opening.firm)+sum(opening.household_notes)
    require(old+broad+issuer_broad==period.metrics["broad_money_cents"],"period monetary bridge disagrees")
