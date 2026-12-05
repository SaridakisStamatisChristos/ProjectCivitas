"""Independent legal-identity replay over existing lifecycle/ledger evidence."""
from __future__ import annotations
from collections import Counter
from copy import deepcopy
from dataclasses import replace
from civitas.firm_registry import FirmIdentity

class FirmIdentityAuditError(AssertionError):
    pass

def audit_firm_identity(opening, closing, period):
    records=list(opening.records)
    active=list(opening.active_ids)
    period_ids=list(active)
    step=period.metrics["step"]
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
            owners=tuple(map(int,closing.firm_owner_households[slot]))
            cents=life["contribution_cents"]
            q,r=divmod(cents,len(owners))
            expected_contributions=Counter({(slot,h):q+int(i<r) for i,h in enumerate(owners) if q+int(i<r)})
            actual=Counter({key:value for key,value in contributions.items() if key[0]==slot})
            if actual!=expected_contributions:
                raise FirmIdentityAuditError("entry capitalization differs from funded owner contributions")
            expected=FirmIdentity(len(records),slot,genesis.sector,genesis.region,step-1,None,owners,cents,"owner_recapitalization")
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
    return {"created":len(records),"closed":sum(r.closed_step is not None for r in records)}
