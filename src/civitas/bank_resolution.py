"""Synthetic interbank funding and explicit insolvency loss allocation.

All changes use the authoritative paired-claim ledger. This is a declared
model hierarchy, not a representation of real statutory resolution law.
"""
from collections import defaultdict
from civitas.deposit_settlement import asset, liability
from civitas.monetary_ledger import MonetaryLedger, Instrument, Posting, equity, allowance, bounded, token
from civitas.numeric import I64_MAX


def _allocate(amount,weights):
    """Integer largest remainder allocation, stable identity tie-break."""
    bounded(amount,"allocation")
    if amount>sum(weights.values()) or any(type(v) is not int or v<0 for v in weights.values()):
        raise ValueError("allocation exceeds eligible claims")
    if not amount:return {}
    total=sum(weights.values())
    parts={k:divmod(amount*v,total) for k,v in weights.items()}
    result={k:q for k,(q,_) in parts.items()}
    for k in sorted(parts,key=lambda k:(-parts[k][1],k))[:amount-sum(result.values())]:
        result[k]+=1
    return {k:v for k,v in result.items() if v}


def _post(ledger,step,kind,reference,pairs,opened=(),closed=()):
    return ledger.transact(sequence=ledger.next_sequence,step=step,kind=kind,reference=reference,
             postings=tuple(Posting(a,v) for a,v in pairs if v),opened=opened,closed=closed)


def _reserve(network,bank):
    if bank not in network.banks:raise ValueError("unknown commercial bank")
    return network._reserve_registry()[bank]


def _reserve_transfer(network,source,destination,amount):
    x,y=_reserve(network,source),_reserve(network,destination)
    return [(asset(x),-amount),(liability(x),amount),(asset(y),amount),(liability(y),-amount)]


def funding_offer(network,lender,borrower,requested):
    """No pooling: lender's surplus liquidity and weighted capital constrain offer."""
    bounded(requested,"requested funding",1)
    if lender==borrower:raise ValueError("self funding")
    _reserve(network,lender);_reserve(network,borrower)
    ledger=network.ledger;c=network.currency;p=network.policies[lender]
    if min(ledger.sector_book(b,c)["equity_minor"] for b in (lender,borrower))<=0:return 0
    rows=ledger.positions()
    reserves=network.reserve_balances()[lender]
    dep=sum(r["principal_minor"] for r in rows if r["kind"]=="deposit" and r["debtor"]==lender and r["currency"]==c)
    loans=[r for r in rows if r["kind"]=="loan" and r["creditor"]==lender and r["currency"]==c]
    own=sum(r["principal_minor"] for r in loans if r["debtor"]==borrower)
    weighted=sum(r["principal_minor"]*network.banks[lender].risk_weight(r["debtor"]) for r in loans)
    eq=ledger.sector_book(lender,c)["equity_minor"]
    liquid=reserves-p.reserve_buffer_minor-(dep*p.reserve_bps+9999)//10000
    capital=(eq*100000000//p.capital_bps-weighted)//network.banks[lender].risk_weight(borrower) if p.capital_bps else I64_MAX
    concentration=eq*p.concentration_equity_bps//10000-own if p.concentration_equity_bps is not None else I64_MAX
    return max(0,min(requested,liquid,capital,concentration,p.borrower_limit_minor-own))


def fund_interbank(network,ident,lender,borrower,amount,*,rate_bps,maturity_step,step):
    network._time(step)
    bounded(amount,"funding principal",1)
    if amount>funding_offer(network,lender,borrower,amount):raise ValueError("insufficient funded offer")
    inst=Instrument(ident,"loan",network.currency,lender,borrower,step,maturity_step,
                    rate_bps,provenance="interbank_funding")
    pairs=_reserve_transfer(network,lender,borrower,amount)+[(asset(ident),amount),(liability(ident),-amount)]
    event=_post(network.ledger,step,"interbank_funding",ident,pairs,(inst,))
    network._clock=step
    return event


def _funding_claim(network,ident):
    row=network.ledger.position(ident)
    if (row["kind"]!="loan" or row["currency"]!=network.currency or row["status"]!="open"
            or row["creditor"] not in network.banks or row["debtor"] not in network.banks
            or row["provenance"]!="interbank_funding"):
        raise ValueError("not an open interbank funding claim")
    return row


def accrue_funding(network,ident,amount,*,step):
    network._time(step)
    r=_funding_claim(network,ident)
    bounded(amount,"funding interest",1)
    if step<=r["opened_step"]:raise ValueError("funding accrual before subsequent period")
    event=network.banks[r["creditor"]].accrue_interest(ident,amount,step=step,reference="interbank_accrual")
    network._clock=step
    return event


def repay_funding(network,ident,amount,*,component,step):
    network._time(step);r=_funding_claim(network,ident)
    if component not in ("principal","interest"):raise ValueError("invalid funding service component")
    outstanding=r[component+"_minor"];bounded(amount,"funding repayment",1,outstanding)
    if component=="principal" and r["interest_minor"]:raise ValueError("interest ranks before principal")
    pairs=_reserve_transfer(network,r["debtor"],r["creditor"],amount)
    pairs.extend([(asset(ident,component),-amount),(liability(ident,component),amount)])
    closed=()
    if component=="principal":
        release=max(0,r["allowance_minor"]-(outstanding-amount))
        if release:pairs.extend([(allowance(ident),release),(equity(r["creditor"],network.currency),-release)])
        if amount==outstanding:closed=(ident,)
    event=_post(network.ledger,step,"interbank_repayment",ident,pairs,closed=closed)
    network._clock=step
    return event


def _loss_plan(ledger,bank,currency,protected_cap):
    """Equity, junior interbank debt, uncovered issuer debt, then deposits.

    This synthetic waterfall protects the pledge up to its live net book
    principal. Issuer deficiency ranks below both deposit classes; junior
    commercial funding ranks below that deficiency. No reserve creation.
    Per-household deposit cap spans accounts.
    """
    bounded(protected_cap,"household priority cap")
    deficit=max(0,-ledger.sector_book(bank,currency)["equity_minor"])
    rows=[r for r in ledger.positions() if r["debtor"]==bank and r["currency"]==currency and r["status"]=="open"]
    issuer=ledger.issuer(currency);junior={};deficiency={};pledged=set()
    for r in rows:
        if r["kind"]=="deposit":continue
        n=r["principal_minor"]+r["interest_minor"]
        if r["kind"]=="loan" and ledger.entity_kind(r["creditor"])=="bank":junior[r["id"]]=n
        elif (r["kind"]=="loan" and r["creditor"]==issuer and r["id"].startswith("cbfacility:")
              and r["provenance"].startswith("pledge:") and not r["allowance_minor"]):
            c=ledger.position(r["provenance"][len("pledge:"):])
            if c["id"] in pledged or c["kind"]!="loan" or c["creditor"]!=bank or c["currency"]!=currency:
                raise ValueError("invalid resolution collateral")
            pledged.add(c["id"])
            coverage=c["principal_minor"]-c["allowance_minor"] if c["status"]=="open" else 0
            deficiency[r["id"]]=max(0,n-coverage)
        else:raise ValueError("unsupported resolution creditor class")
    remaining=deficit
    debt=_allocate(min(remaining,sum(junior.values())),junior);remaining-=sum(debt.values())
    issuer_loss=_allocate(min(remaining,sum(deficiency.values())),deficiency);remaining-=sum(issuer_loss.values())
    protected={};unprotected={};used=defaultdict(int)
    for r in sorted(rows,key=lambda r:r["id"]):
        if r["kind"]!="deposit":continue
        n=r["principal_minor"];owner=r["creditor"]
        senior=min(n,max(0,protected_cap-used[owner])) if ledger.entity_kind(owner)=="household" else 0
        used[owner]+=senior;protected[r["id"]]=senior;unprotected[r["id"]]=n-senior
    low=_allocate(min(remaining,sum(unprotected.values())),unprotected);remaining-=sum(low.values())
    high=_allocate(min(remaining,sum(protected.values())),protected);remaining-=sum(high.values())
    if remaining:raise ValueError("resolution deficit exceeds eligible creditor claims")
    return {"deficit":deficit,"junior_debt":debt,"unprotected":low,"protected":high,
            **({"issuer_debt":issuer_loss} if deficiency else {})}


def _resolution_postings(ledger,bank,currency,plan):
    pairs=[];closed=[]
    for ident,loss in sorted({**plan["junior_debt"],**plan.get("issuer_debt",{})}.items()):
        r=ledger.position(ident);creditor=r["creditor"]
        interest=min(loss,r["interest_minor"]);principal=loss-interest
        used=min(principal,r["allowance_minor"])
        pairs.extend([(asset(ident,"interest"),-interest),(liability(ident,"interest"),interest),
                      (asset(ident),-principal),(liability(ident),principal),
                      (allowance(ident),used),(equity(creditor,currency),loss-used),
                      (equity(bank,currency),-loss)])
        if principal==r["principal_minor"] and interest==r["interest_minor"]:closed.append(ident)
    for ident in sorted(set(plan["unprotected"])|set(plan["protected"])):
        n=plan["unprotected"].get(ident,0)+plan["protected"].get(ident,0)
        owner=ledger.position(ident)["creditor"]
        pairs.extend([(asset(ident),-n),(liability(ident),n),
                      (equity(owner,currency),n),(equity(bank,currency),-n)])
    return pairs,tuple(closed)


def resolve_bank(network,bank,*,protected_cap,step):
    """Atomic loss recognition. No reserve creation and no compensation promise."""
    network._time(step);_reserve(network,bank)
    ledger=network.ledger;c=network.currency
    plan=_loss_plan(ledger,bank,c,protected_cap)
    if not plan["deficit"]:return None
    reference=f"resolution:{bank}:{protected_cap}"
    token(reference)
    pairs,closed=_resolution_postings(ledger,bank,c,plan)
    event=_post(ledger,step,"bank_resolution",reference,pairs,closed=closed)
    network._clock=step
    if ledger.sector_book(bank,c)["equity_minor"]!=0:raise AssertionError("resolution did not reconcile")
    return {"sequence":event.sequence,**plan}


def _replay_prefix(ledger,stop):
    # Independent rebuild from journal, not mutable snapshots at resolution time.
    data=ledger.to_dict()
    result=MonetaryLedger(data.get("genesis_entities",data["entities"]),data["currencies"],data["issuers"],schema_version=data["schema_version"])
    for e in ledger.events[:stop]:
        result.transact(sequence=e.sequence,step=e.step,kind=e.kind,reference=e.reference,
                        postings=e.postings,opened=e.opened,closed=e.closed)
    return result


def funded_protection(network,resolution_sequence,treasury_deposit,*,authorized_limit,step):
    """One bounded appropriation per resolution, paid from actual treasury funds.

    Only senior household losses are eligible. No payment from a failing
    institution's own treasury deposit; no new reserve/deposit issuance.
    """
    network._time(step);ledger=network.ledger;c=network.currency
    bounded(authorized_limit,"authorized protection")
    bounded(resolution_sequence,"resolution sequence",0,len(ledger.events)-1)
    e=ledger.events[resolution_sequence]
    if e.kind!="bank_resolution" or not e.reference.startswith("resolution:"):
        raise ValueError("not a bank resolution event")
    ref=f"protection:{resolution_sequence}"
    if any(x.reference==ref for x in ledger.events):raise ValueError("resolution protection already paid")
    bank,cap=e.reference[len("resolution:"):].rsplit(":",1)
    prior=_replay_prefix(ledger,resolution_sequence)
    plan=_loss_plan(prior,bank,c,int(cap))
    expected,closed=_resolution_postings(prior,bank,c,plan)
    if e.postings!=tuple(Posting(a,v) for a,v in expected if v) or e.closed!=closed:
        raise ValueError("resolution evidence differs from loss plan")
    treasury=network._deposit(treasury_deposit)
    if ledger.entity_kind(treasury["creditor"])!="treasury" or treasury["debtor"]==bank:
        raise ValueError("protection needs a separate treasury funding bank")
    payer=treasury["debtor"]
    if ledger.sector_book(payer,c)["equity_minor"]<=0:raise ValueError("protection funding bank insolvent")
    # Treasury's current balance and actual settlement liquidity are hard bounds.
    amount=min(authorized_limit,treasury["principal_minor"],network.reserve_balances()[payer],sum(plan["protected"].values()))
    if not amount:return {"paid":0,"payouts":{}}
    payouts=_allocate(amount,plan["protected"])
    pairs=[]
    for ident,n in sorted(payouts.items()):
        r=network._deposit(ident)
        if r["debtor"]!=bank or ledger.entity_kind(r["creditor"])!="household":
            raise ValueError("invalid protection recipient")
        pairs.extend((p.account,p.delta) for p in network._payment_postings(treasury_deposit,ident,n))
    event=_post(ledger,step,"funded_deposit_protection",ref,pairs)
    network._clock=step
    return {"paid":amount,"payouts":payouts,"sequence":event.sequence}
