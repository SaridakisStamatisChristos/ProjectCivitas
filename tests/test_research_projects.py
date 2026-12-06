from copy import deepcopy
from dataclasses import replace
import pytest
from civitas.engine import Simulation
from civitas.persistence import checkpoint_save,checkpoint_load
from civitas.research_projects import advance,audit,rights,reservations
from test_technology import config,technique

def project(id="p",firm_id=1,**kw):
    return dict(id=id,step=0,firm_id=firm_id,technique="process@1",workers=2,wage_cents=20,capital_units=2,resource_units=3,success_bps=10000)|kw

def scenario(projects,ip="exclusive",**kw):
    c=config(firms_per_sector=1,capital_enabled=True,initial_capital_units_per_firm=5,cost_basis_accounting_enabled=True,firm_lifecycle_enabled=True,firm_identity_mode="legal_entity_v1",labor_participation=1,transaction_trace=True,**kw)
    f=next(i for i,s in enumerate(c.sectors) if s.name=="goods")
    projects=[dict(p,firm_id=f) if p["firm_id"]==1 else p for p in projects]
    return replace(c,technology=dict(c.technology,research=dict(ip=ip,projects=projects)))

def test_funded_research_and_failure():
    c=scenario([project(success_bps=0)]);sim=Simulation(c);s=sim.state;before=deepcopy(s)
    events=advance(s,c);audit(before,s,events,c);e=events[0]
    assert e["status"]=="failure" and e["cents"]==40 and e["resource_units"]==3
    assert s.resource==before.resource-3 and s.total_money()==before.total_money()
    assert not s.technology.available
    assert reservations(s,0)==({0,1},{e["slot"]:2})
    with pytest.raises(AssertionError):audit(before,s,[dict(e,cents=41)],c)

def test_research_exact_resume_and_rights(tmp_path):
    c=scenario([project()]);sim=Simulation(c);p=sim.step()
    e=p.technology_transactions[-1]
    assert e["status"]=="success" and p.metrics["research_workers"]==2
    assert all(sim.state.last_employment[w]==-1 for w in e["workers"])
    assert rights(sim.state,c,"process@1")==e["firm_id"]
    assert sim.state.total_money()==sim.state.initial_total_money
    path=tmp_path/"rd.npz";checkpoint_save(path,c,sim.state,sim.rng.bit_generator.state)
    cfg,st,rng=checkpoint_load(path);other=Simulation(cfg,state=st,rng_state=rng)
    assert sim.step().metrics==other.step().metrics
    st.technology.research["p"]["draw"]="0"*64
    with pytest.raises(ValueError):st.technology.validate(st,cfg)

def test_no_free_or_double_spending():
    c=scenario([project("a",success_bps=0,capital_units=4),project("b",capital_units=2)])
    sim=Simulation(c);p=sim.step()
    assert [e["status"] for e in p.technology_transactions]==["failure","capital"]
    assert p.metrics["research_spending_cents"]==40
    c=scenario([project(wage_cents=1000000000)])
    p=Simulation(c).step();assert p.technology_transactions[0]["status"]=="unfunded" and p.metrics["research_spending_cents"]==0

def test_seeded_outcomes_and_open_rights():
    c=scenario([project(success_bps=5000)],ip="open")
    outcomes=[]
    for seed in range(12):
        cfg=replace(c,seed=seed);a,b=Simulation(cfg),Simulation(cfg)
        x,y=a.step(),b.step();assert x.technology_transactions==y.technology_transactions
        e=x.technology_transactions[0];outcomes.append(e["status"])
        if e["status"]=="success":assert rights(a.state,cfg,"process@1")=="open"
    assert set(outcomes)=={"success","failure"}

def test_invalid_project():
    with pytest.raises(ValueError):Simulation(scenario([project(workers=0)]))
