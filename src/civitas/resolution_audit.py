"""Independent replay of engine deposit loss and treasury protection flows."""
from fractions import Fraction


def require(ok,message):
    if not ok:raise AssertionError(message)


def allocate(amount,weights):
    if not amount:return {}
    total=sum(weights.values())
    require(0<amount<=total,"invalid resolution amount")
    exact={k:Fraction(amount*n,total) for k,n in weights.items()}
    rounded={k:int(v) for k,v in exact.items()}
    for k in sorted(exact,key=lambda k:(rounded[k]-exact[k],k))[:amount-sum(rounded.values())]:
        rounded[k]+=1
    return {k:n for k,n in rounded.items() if n}


def deltas(events):
    """Signed deposit movements, distinct from ordinary cash transfer journal."""
    for e in events:
        if e["kind"]=="bank_resolution":
            for ident in sorted(set(e["unprotected"])|set(e["protected"])):
                yield ident,-(e["unprotected"].get(ident,0)+e["protected"].get(ident,0))
        elif e["kind"]=="funded_deposit_protection":
            yield "government:0",-e["paid"]
            for ident,n in sorted(e["payouts"].items()):yield ident,n


def audit_resolution(replay,contracts,period):
    """Check exact closing resolution and appropriations from independent stocks."""
    policy=replay.scenario.deposit_resolution
    events=[e for e in period.bank_transactions if e["kind"] in ("bank_resolution","funded_deposit_protection")]
    if policy is None:
        require(not events,"unexpected resolution event")
        return
    require(replay.accounts is not None,"resolution requires per-account stocks")
    cap=policy["protected_cap_minor"];budget=policy["protection_budget_minor"]
    cursor=0;haircuts=protected_loss=paid=count=0
    def bank(ident):
        return replay.bank_for_account(ident)
    def bank_equity(b):
        loans=[x for x in contracts if replay.lender_for(x[1])==b]
        from civitas.funding_audit import net_value
        return replay.reserve[b]+sum(x[2]+x[9]-replay.allowances.get(x[5],0) for x in loans)-replay.local[b]+net_value(replay.funding,b)-replay.facility_debt(b)+replay.bill_assets(b)
    def apply(ident,delta):
        k,i=ident.split(":")
        replay.accounts[ident]+=delta
        require(replay.accounts[ident]>=0,"negative resolution deposit")
        replay.local[bank(ident)]+=delta
        replay.deposits+=delta
        if k in ("household","savings"):replay.households+=delta
    def take(expected):
        nonlocal cursor
        require(cursor<len(events),"missing resolution trace")
        event=events[cursor];cursor+=1
        require(type(event.get("sequence")) is int and event["sequence"]>=0,"invalid monetary sequence")
        require(event=={**expected,"sequence":event["sequence"]},"resolution trace disagrees with independent creditor oracle")
        return event["sequence"]
    for _ in range(replay.scenario.contagion_resolution_rounds or 1):
        for b in sorted(replay.rows):
            loss=max(0,-bank_equity(b))
            if not loss:continue
            count+=1
            low={};high={};used={}
            for ident,n in sorted(replay.accounts.items()):
                if bank(ident)!=b:continue
                k,i=ident.split(":")
                senior=min(n,max(0,cap-used.get(i,0))) if k in ("household","savings") else 0
                if k in ("household","savings"):used[i]=used.get(i,0)+senior
                low[ident]=n-senior;high[ident]=senior
            junior={};cuts={}
            if replay.funding is not None:
                rows=replay.funding["contracts"]
                debt={i:x["principal"]+x["interest"] for i,x in rows.items() if x["borrower"]==b}
                junior=allocate(min(loss,sum(debt.values())),debt)
                for ident,n in sorted(junior.items()):
                    row=rows[ident];interest=min(n,row["interest"]);principal=n-interest
                    row["interest"]-=interest;row["principal"]-=principal
                    cuts[ident]={"principal":principal,"interest":interest}
                    if not row["principal"] and not row["interest"]:del rows[ident]
            rest=loss-sum(junior.values())
            collateral={f"loan:{x[5]}":x[2]-replay.allowances.get(x[5],0) for x in contracts if replay.lender_for(x[1])==b}
            claims={i:x for i,x in replay.facilities.items() if x["bank"]==b}
            uncovered={i:max(0,x["principal"]+x["interest"]-collateral.get(x["collateral"],0)) for i,x in claims.items()}
            issuer=allocate(min(rest,sum(uncovered.values())),uncovered)
            issuer_cuts={}
            for ident,n in sorted(issuer.items()):
                row=replay.facilities[ident];interest=min(n,row["interest"]);principal=n-interest
                row["interest"]-=interest;row["principal"]-=principal
                issuer_cuts[ident]={"principal":principal,"interest":interest}
                if not row["principal"]+row["interest"]:del replay.facilities[ident]
            rest-=sum(issuer.values())
            first=allocate(min(rest,sum(low.values())),low)
            second=allocate(rest-sum(first.values()),high)
            seq=take({"kind":"bank_resolution","bank":b,"deficit":loss,"junior_debt":junior,
                      "unprotected":first,"protected":second,
                      **({"funding_writeoffs":cuts} if replay.funding is not None else {}),
                      **({"issuer_debt":issuer,"issuer_writeoffs":issuer_cuts} if claims else {})})
            for ident in sorted(set(first)|set(second)):apply(ident,-first.get(ident,0)-second.get(ident,0))
            require(bank_equity(b)==0,"resolved equity not zero")
            haircuts+=rest;protected_loss+=sum(second.values())
            payer=bank("government:0")
            amount=min(budget,replay.accounts["government:0"],replay.reserve[payer],sum(second.values())) if payer!=b and bank_equity(payer)>0 else 0
            if amount:
                payouts=allocate(amount,second)
                take({"kind":"funded_deposit_protection","bank":b,"resolution_sequence":seq,
                      "paid":amount,"payouts":payouts})
                apply("government:0",-amount);replay.reserve[payer]-=amount
                for ident,n in sorted(payouts.items()):
                    apply(ident,n);replay.reserve[b]+=n
                budget-=amount;paid+=amount
        if not any(bank_equity(b)<0 for b in replay.rows):break
    require(cursor==len(events),"unconsumed resolution events")
    replay.haircuts=haircuts
    m=period.metrics
    require(m["bank_resolutions_count"]==count and m["bank_protection_paid_cents"]==paid
            and m["bank_protected_loss_cents"]==protected_loss,"resolution metrics disagree")
