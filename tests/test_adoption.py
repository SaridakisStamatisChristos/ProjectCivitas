from copy import deepcopy
from dataclasses import replace
import pytest
from civitas.engine import Simulation
from civitas.persistence import checkpoint_save,checkpoint_load
from civitas.adoption import active_techniques,advance,audit
from test_technology import config,technique
from test_research_projects import project

def request(id="learn",firm_id=2,**kw):
    return dict(id=id,step=0,firm_id=firm_id,technique="process@1",delay=2,workers=1,wage_cents=10,skill_gain_bps=2500,fee_cents=5,license_cents=20)|kw

def scenario(requests,mode="open",research=None,**kw):
    c=config(initial=["process@1"] if research is None else [],firms_per_sector=2,capital_enabled=True,initial_capital_units_per_firm=50,cost_basis_accounting_enabled=True,firm_lifecycle_enabled=True,firm_identity_mode="legal_entity_v1",labor_participation=1,transaction_trace=True,**kw)
    technology=dict(c.technology,adoption=dict(mode=mode,requests=requests))
    if research is not None:technology["research"]=research
    return replace(c,technology=technology)

def test_paid_training_delay_and_restart(tmp_path):
    c=scenario([request()]);sim=Simulation(c)
    p=sim.step();e=p.technology_transactions[-1]
    assert e["status"]=="pending" and e["cents"]==15 and e["training"][0]["after"]>e["training"][0]["before"]
    assert sim.state.last_employment[e["training"][0]["person"]]==-1
    assert active_techniques(sim.state)=={}
    path=tmp_path/"pending.npz";checkpoint_save(path,c,sim.state,sim.rng.bit_generator.state)
    cfg,st,rng=checkpoint_load(path);other=Simulation(cfg,state=st,rng_state=rng)
    for _ in range(2):
        a,b=sim.step(),other.step();assert a.metrics==b.metrics and a.technology_transactions==b.technology_transactions
    assert a.technology_transactions[-1]["status"]=="adopted"
    assert active_techniques(sim.state)=={2:"process@1"}
    assert sim.state.total_money()==sim.state.initial_total_money
    sim.state.technology.adoption["learn"]["fee_cents"]=100
    with pytest.raises(ValueError):sim.state.technology.validate(sim.state,c)

@pytest.mark.parametrize("mode,reason",[("none","diffusion_disabled"),("open","exclusive_right"),("regional","exclusive_right")])
def test_exclusive_and_zero_diffusion(mode,reason):
    research=dict(ip="exclusive",projects=[project(firm_id=2)])
    c=scenario([request(firm_id=3,step=1)],mode,research);sim=Simulation(c)
    sim.step();p=sim.step()
    assert p.technology_transactions[-1]["reason"]==reason
    assert p.metrics["technology_adoption_spending_cents"]==0

def test_market_license_and_no_same_period_knowledge():
    research=dict(ip="exclusive",projects=[project(firm_id=2)])
    c=scenario([request("early",3),request("later",3,step=1)],"market",research)
    sim=Simulation(c);p=sim.step()
    assert p.technology_transactions[-1]["reason"]=="unavailable"
    p=sim.step();e=p.technology_transactions[-1]
    assert e["status"]=="pending" and e["licensor"]==2 and e["license_cents"]==20 and e["cents"]==35
    assert sim.state.total_money()==sim.state.initial_total_money

def test_independent_paid_settlement_and_duplicate_labor():
    c=scenario([request("a"),request("b",3)])
    sim=Simulation(c);s=sim.state;before=deepcopy(s)
    events=advance(s,c);audit(before,s,events,c)
    assert events[0]["training"][0]["person"]!=events[1]["training"][0]["person"]
    assert s.total_money()==before.total_money()
    with pytest.raises(AssertionError):audit(before,s,[dict(events[0],cents=0),events[1]],c)

def test_regional_knowledge_boundary():
    research=dict(ip="open",projects=[project(firm_id=2)])
    c=scenario([request(firm_id=3,step=1)],"regional",research,market_regions=2)
    s=Simulation(c);s.step();p=s.step()
    assert p.technology_transactions[-1]["reason"]=="no_regional_source"

def test_no_adoption_unfunded_and_bad_delay():
    c=scenario([request(wage_cents=1000000000)])
    p=Simulation(c).step();assert p.technology_transactions[0]["reason"]=="unfunded"
    with pytest.raises(ValueError):Simulation(scenario([request(delay=0)]))
