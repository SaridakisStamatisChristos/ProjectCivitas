from copy import deepcopy
from dataclasses import replace
import pytest
from civitas.engine import Simulation
from civitas.balance_sheet import capture_book_snapshot
from civitas.firm_claims_audit import capture_contracts, audit_claims_period, ClaimsAuditError
from research.run_firm_lifecycle import scenario, engineered_opening
from research.run_legal_firm_lifecycle import run


def test_independent_replay_rejects_mutated_claims_and_salvage():
    c=replace(scenario(1),firm_identity_mode="legal_entity_v1",
              creditor_priority_rule="seniority_pro_rata_v1",firm_salvage_enabled=True)
    sim=Simulation(c)
    engineered_opening(sim)
    book=capture_book_snapshot(sim.state,c)
    opening=capture_contracts(sim.state)
    p=sim.step()
    audit_claims_period(book,opening,sim.state,p,c)
    bad=deepcopy(p)
    bad.metrics["liquidation_default_cents"]+=1
    with pytest.raises(ClaimsAuditError):
        audit_claims_period(book,opening,sim.state,bad,c)
    bad=deepcopy(p)
    event=next(e for e in bad.transactions if e["reason"]=="loan_repayment")
    event["cents"]+=1
    with pytest.raises(ClaimsAuditError):
        audit_claims_period(book,opening,sim.state,bad,c)
    bad=deepcopy(p)
    event=next(e for e in bad.physical_transactions if e["kind"].startswith("salvage_"))
    event["units"]+=1
    with pytest.raises(ClaimsAuditError):
        audit_claims_period(book,opening,sim.state,bad,c)


@pytest.mark.parametrize("stress",[False,True])
def test_matched_lifecycle_research(stress):
    row=run(1,stress,0.1)
    assert len(row["arms"])==3
    assert all(len(a["periods"])==12 for a in row["arms"].values())
    if stress:
        assert row["arms"]["funded_salvage"]["defaults"]<row["arms"]["zero_salvage"]["defaults"]
