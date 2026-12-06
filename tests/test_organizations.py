from copy import deepcopy
from dataclasses import replace
import numpy as np
import pytest
from civitas.engine import Simulation
from civitas.balance_sheet import capture_book_snapshot
from civitas.organizations import plan,settle,audit_plan,contracts
from civitas.persistence import checkpoint_save,checkpoint_load
from test_governance import world

def contract(form,default=10000,votes=()):
    return dict(form=form,default_payout_bps=default,votes=list(votes))

def row(f,form,default=10000,votes=()):
    return dict(firm_id=f,contract=contract(form,default,votes))

def org(initial,transitions=(),**kwargs):
    c=world(proposals=[],firm_identity_mode="legal_entity_v1",firm_lifecycle_enabled=True,cost_basis_accounting_enabled=True,**kwargs)
    return replace(c,governance=dict(c.governance,organizations=dict(version=1,initial=initial,transitions=list(transitions))))

def vote(voter,payout_bps):
    return dict(voter=voter,payout_bps=payout_bps)

def test_worker_distribution_preserves_legal_title():
    c=org([row(0,"cooperative",votes=[vote(0,5000),vote(1,10000),vote(99,0)])])
    sim=Simulation(c);s=sim.state;s.last_employment[:]=-1;s.last_employment[:2]=0
    before=deepcopy(s)
    r=settle(s,c,0,contracts(s,c)[0],101)
    assert r["authority"]=="workers" and r["votes"]==2 and r["payout_bps"]==5000
    assert r["cents"]==50 and r["payments"]==[dict(id=0,cents=25),dict(id=1,cents=25)]
    np.testing.assert_array_equal(s.firm_owner_households[0],before.firm_owner_households[0])
    assert s.total_money()==before.total_money()
    bad=dict(r,payout_bps=10000)
    with pytest.raises(AssertionError):audit_plan(before,c,0,contracts(before,c)[0],101,bad)

def test_investor_creditor_protection():
    c=org([row(0,"investor")]);s=Simulation(c).state
    owner=int(s.firm_owner_households[0][0])
    ct=contract("investor",votes=[vote(owner,10000),vote(999,0)])
    r=plan(s,c,0,ct,101)
    assert r["votes"]==1 and r["cents"]==101
    s.firm_loan_liabilities_cents[0]=int(s.firm_cash[0])-5
    assert plan(s,c,0,ct,101)["cents"]==5

def test_public_treasury_title_and_cash():
    c=org([row(0,"public")]);s=Simulation(c).state
    assert len(s.firm_owner_households[0])==0
    before=deepcopy(s);book=capture_book_snapshot(s,c)
    r=settle(s,c,0,contracts(s,c)[0],100)
    assert r["asset_title"]=="treasury" and r["destination"]=="government"
    assert s.gov_cash==before.gov_cash+100 and s.firm_cash[0]==before.firm_cash[0]-100
    assert s.total_money()==before.total_money()
    assert capture_book_snapshot(s,c)!=None

def test_transition_and_checkpoint(tmp_path):
    c=org([row(0,"investor"),row(1,"public")],[
      dict(id="private",step=1,firm_id=0,contract=contract("cooperative")),
      dict(id="public",step=1,firm_id=1,contract=contract("investor"))])
    sim=Simulation(c);sim.step()
    p=tmp_path/"org.npz";checkpoint_save(p,c,sim.state,sim.rng.bit_generator.state)
    cfg,st,rng=checkpoint_load(p);other=Simulation(cfg,state=st,rng_state=rng)
    a,b=sim.step(),other.step()
    assert a.metrics==b.metrics and a.governance_transactions==b.governance_transactions
    events=[e for e in a.governance_transactions if e["kind"]=="organization_transition"]
    assert {e["transition"]:e["status"] for e in events}=={"private":"changed","public":"rejected"}
    assert contracts(sim.state,c)[0]["form"]=="cooperative"
    checkpoint_save(p,c,sim.state,sim.rng.bit_generator.state)
    cfg,st,rng=checkpoint_load(p)
    assert st.governance.organization_transitions==sim.state.governance.organization_transitions

def test_no_uncompensated_title_conversion():
    with pytest.raises(ValueError):
        Simulation(org([row(0,"investor")],[dict(id="conversion",step=1,firm_id=0,contract=contract("public"))]))

def test_economic_organization_events():
    c=org([row(0,"public"),row(1,"cooperative")],population=40,household_size=1,
          firms_per_sector=1,initial_household_cash_cents=100000,labor_participation=1)
    sim=Simulation(c);money=sim.state.total_money();events=[]
    for _ in range(8):
        result=sim.step()
        assert sim.state.total_money()==money
        events.extend(e for e in result.governance_transactions if e["kind"]=="organization_distribution")
    assert {e["form"] for e in events}=={"public","cooperative"}
    assert any(e["cents"]>0 for e in events)
    assert all(sum(p["cents"] for p in e["payments"])==e["cents"] for e in events)
