"""Independent legal-identity replay over existing lifecycle/ledger evidence."""
from __future__ import annotations
from collections import Counter
from copy import deepcopy
from dataclasses import replace
from civitas.firm_registry import FirmIdentity

class FirmIdentityAuditError(AssertionError):
    pass

def audit_firm_identity(opening, closing, period, *, scenario=None, opening_cash=None):
    records=list(opening.records)
    active=list(opening.active_ids)
    period_ids=list(active)
    step=period.metrics["step"]
    cash=list(opening_cash) if opening_cash is not None else None
    incorporation_count=0
    if len(period.firm_identity_transactions)!=len(period.lifecycle_transactions):
        raise FirmIdentityAuditError("identity transitions missing or duplicated")
    contributions=Counter()
    for tx in period.transactions:
        if tx["reason"]=="firm_capital_contribution":
            contributions[(tx["destination_id"],tx["source_id"])]+=tx["cents"]
    for event, life in zip(period.firm_identity_transactions,period.lifecycle_transactions,strict=True):
        slot=life["firm"]
        if not 0<=slot<len(active) or set(event)!={"kind","record"}:
            raise FirmIdentityAuditError("invalid identity evidence")
        if life["kind"]=="firm_reentry":
            if active[slot] is not None or event["kind"]!="identity_open":
                raise FirmIdentityAuditError("entry identity does not occupy vacant slot")
            genesis=records[slot]
            owners=tuple(event["record"]["owners"]) if scenario is not None and scenario.equity_market_policy is not None else tuple(map(int,closing.firm_owner_households[slot]))
            cents=life["contribution_cents"]
            origin=event["record"].get("origin")
            subscriptions=None
            if origin=="incorporation":
                if scenario is None or cash is None or scenario.firm_entry_mode!="incorporation_v1":
                    raise FirmIdentityAuditError("incorporation needs opening funding evidence")
                incorporation_count+=1
                if incorporation_count>scenario.incorporation_max_per_period or len(owners)!=scenario.incorporation_owner_count:
                    raise FirmIdentityAuditError("incorporation exceeds configured limit")
                q,r=divmod(cents,len(owners))
                ranking=sorted(range(len(cash)),key=lambda h:(-max(0,cash[h]-scenario.incorporation_household_reserve_cents),h))
                selected=sorted((h,q+int(i<r)) for i,h in enumerate(ranking[:len(owners)]))
                if tuple(h for h,_ in selected)!=owners or any(cash[h]-amount<scenario.incorporation_household_reserve_cents for h,amount in selected):
                    raise FirmIdentityAuditError("incorrect or unfunded independent investor selection")
                subscriptions=tuple(amount for _,amount in selected)
                expected_contributions=Counter({(slot,h):amount for h,amount in selected})
                for h,amount in selected:
                    cash[h]-=amount
            else:
                q,r=divmod(cents,len(owners))
                expected_contributions=Counter({(slot,h):q+int(i<r) for i,h in enumerate(owners) if q+int(i<r)})
            actual=Counter({key:value for key,value in contributions.items() if key[0]==slot})
            if actual!=expected_contributions:
                raise FirmIdentityAuditError("entry capitalization differs from funded owner contributions")
            expected=FirmIdentity(len(records),slot,genesis.sector,genesis.region,step-1,None,owners,cents,
                "incorporation" if subscriptions is not None else "owner_recapitalization",subscriptions)
            records.append(expected)
            active[slot]=period_ids[slot]=expected.firm_id
        elif life["kind"]=="firm_liquidation":
            firm_id=active[slot]
            if firm_id is None or event["kind"]!="identity_close":
                raise FirmIdentityAuditError("liquidation references a stale identity")
            expected=replace(records[firm_id],closed_step=step)
            records[firm_id]=expected
            active[slot]=None
        else:
            raise FirmIdentityAuditError("unknown lifecycle identity action")
        if event["record"]!=expected.to_dict():
            raise FirmIdentityAuditError("identity record differs from independently replayed lifecycle")
    if records!=closing.firm_registry.records or active!=closing.firm_registry.active_ids or period_ids!=period.firm_period_ids:
        raise FirmIdentityAuditError("legal identity replay differs from final registry or period map")
    for tx in period.transactions:
        for kind,index in [(tx["source"],tx["source_id"]),(tx["destination"],tx["destination_id"])]:
            if kind=="firm" and period_ids[index] is None:
                raise FirmIdentityAuditError("cash transfer addressed an unoccupied slot")
    for tx in period.noncash_transactions:
        if period_ids[tx["borrower_firm"]] is None:
            raise FirmIdentityAuditError("write-off addressed an unoccupied slot")
    for contract in closing.loans:
        if active[contract.borrower_firm]!=contract.borrower_legal_id:
            raise FirmIdentityAuditError("loan carried to stale identity")
    if period.metrics.get("legal_firms_created_total")!=len(records) or period.metrics.get("legal_firms_closed_total")!=sum(r.closed_step is not None for r in records):
        raise FirmIdentityAuditError("legal firm counts differ from registry replay")
    if scenario is not None and scenario.firm_entry_mode=="incorporation_v1" and period.metrics.get("firm_incorporations")!=incorporation_count:
        raise FirmIdentityAuditError("incorporation metric differs from funded entry replay")
    return {"created":len(records),"closed":sum(r.closed_step is not None for r in records)}
