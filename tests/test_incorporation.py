from copy import deepcopy
from dataclasses import replace
import numpy as np
import pytest
from civitas.engine import Simulation
from civitas.incorporation import subscription_plan
from civitas.persistence import checkpoint_save,checkpoint_load
from civitas.firm_identity_audit import audit_firm_identity,FirmIdentityAuditError
from test_firm_lifecycle import scenario,bankrupt

def incorporation(**kwargs):
    return scenario(firm_identity_mode="legal_entity_v1",creditor_priority_rule="seniority_pro_rata_v1",
        firm_entry_mode="incorporation_v1",**kwargs)

def test_subscription_plan_rounding_ties_and_reserve():
    assert subscription_plan([100,100,200],total_cents=101,owner_count=2,reserve_cents=20)==((0,50),(2,51))
    assert subscription_plan([49,100],total_cents=100,owner_count=2,reserve_cents=0)==()
    assert subscription_plan([],total_cents=100,owner_count=2,reserve_cents=0)==()

def test_new_independent_owners_and_cash_funded_entity(tmp_path):
    sim=Simulation(incorporation(incorporation_owner_count=2,firm_reentry_contribution_cents=61))
    s=bankrupt(sim)
    original=s.firm_registry.records[0].owners
    sim.step()
    assert s.firm_registry.active_ids==[None,1]
    # Choose opening investors independently of the dissolved firm owners.
    ranking=sorted(range(len(s.household_cash)),key=lambda h:(-int(s.household_cash[h]),h))
    expected=tuple(sorted(ranking[:2]))
    previous=s.total_money()
    s.prices[0]=555
    checkpoint=tmp_path/"before.npz"
    checkpoint_save(checkpoint,sim.scenario,s,sim.rng.bit_generator.state)
    cfg,restored,rng=checkpoint_load(checkpoint)
    p=sim.step()
    q=Simulation(cfg,state=restored,rng_state=rng).step()
    assert p.metrics==q.metrics and p.firm_identity_transactions==q.firm_identity_transactions
    record=s.firm_registry.records[2]
    assert record.origin=="incorporation" and record.firm_id==2
    assert record.owners==expected and tuple(s.firm_owner_households[0])==expected
    assert record.ownership_shares==tuple((h,1,2) for h in expected)
    assert sum(record.subscription_cents)==61
    assert s.firm_registry.records[0].owners==original
    assert s.prices[0]==sim.scenario.sectors[0].price_cents
    assert p.metrics["firm_incorporations"]==1
    assert p.metrics["firm_reentry_contributions_cents"]==61
    assert p.metrics["firm_book_equity_discrepancy_cents"]==0 and s.total_money()==previous
    checkpoint_save(checkpoint,sim.scenario,s,sim.rng.bit_generator.state)
    _,r,_=checkpoint_load(checkpoint)
    assert r.firm_registry.to_dict()==s.firm_registry.to_dict()

def test_reserve_and_unfunded_entry_do_not_mint_money():
    sim=Simulation(incorporation(incorporation_household_reserve_cents=100000))
    s=bankrupt(sim)
    p,q=sim.run(2)
    assert q.metrics["firm_incorporations"]==0
    assert s.firm_registry.active_ids==[None,1]

def test_subscriptions_tampering_rejected():
    sim=Simulation(incorporation(incorporation_owner_count=2))
    s=bankrupt(sim)
    sim.step()
    opening=deepcopy(s.firm_registry)
    cash=tuple(map(int,s.household_cash))
    p=sim.step()
    altered=deepcopy(p)
    event=next(e for e in altered.firm_identity_transactions if e["kind"]=="identity_open")
    event["record"]["subscription_cents"][0]+=1
    with pytest.raises(FirmIdentityAuditError):
        audit_firm_identity(opening,s,altered,scenario=sim.scenario,opening_cash=cash)

def test_config_rejects_unfunded_shares():
    with pytest.raises(ValueError):
        Simulation(incorporation(incorporation_owner_count=3,firm_reentry_contribution_cents=2))
