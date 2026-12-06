from copy import deepcopy
from dataclasses import replace
import pytest
from civitas.model import Scenario
from civitas.engine import Simulation
from civitas.technology import compatibility,advance,audit
from civitas.persistence import checkpoint_save,checkpoint_load

def technique(family="process",revision=1,**kwargs):
    return dict(family=family,revision=revision,sector="goods",prerequisites=[],capital_min_units=0,skill_floor_bps=0,productivity_bps=15000,capacity_units=100,resource_per_unit=1,inputs=[])|kwargs

def release(id,step,technique):
    return dict(id=id,step=step,technique=technique)

def config(techniques=None,initial=(),releases=(),**kwargs):
    raw=dict(version=1,techniques=[technique()] if techniques is None else techniques,initially_known=list(initial),releases=list(releases))
    return Scenario(name="technology",population=20,household_size=2,technology=raw,**kwargs)

def test_release_prerequisite_opening_snapshot_and_restart(tmp_path):
    c=config([technique(),technique(revision=2,prerequisites=["process@1"])],releases=[release("a",0,"process@1"),release("b",0,"process@2"),release("c",1,"process@2")])
    sim=Simulation(c)
    p=sim.step()
    assert [e["status"] for e in p.technology_transactions]==["released","prerequisite"]
    file=tmp_path/"tech.npz";checkpoint_save(file,c,sim.state,sim.rng.bit_generator.state)
    cfg,st,rng=checkpoint_load(file);other=Simulation(cfg,state=st,rng_state=rng)
    a,b=sim.step(),other.step()
    assert a.metrics==b.metrics and a.technology_transactions==b.technology_transactions
    assert a.metrics["technology_known"]==2 and sim.state.technology.available=={"process@1":0,"process@2":1}

@pytest.mark.parametrize("ts,initial",[
    ([technique(prerequisites=["missing@1"])],[]),
    ([technique("a",prerequisites=["b@1"]),technique("b",prerequisites=["a@1"])],[]),
    ([technique(),technique()],[]),
    ([technique(capital_min_units=1)],[]),
    ([technique(resource_per_unit=600001)],[]),
    ([technique(inputs=[dict(commodity="x",numerator=1,denominator=1)])],[]),
    ([technique(),technique(revision=2,prerequisites=["process@1"])],["process@2"]),
])
def test_invalid_registry(ts,initial):
    with pytest.raises(ValueError):Simulation(config(ts,initial))

def test_release_has_no_production_or_rng_effect():
    c=config(releases=[release("publication",0,"process@1")],automation_base=.2)
    a,b=Simulation(c),Simulation(replace(c,technology=None))
    for _ in range(5):
        pa,pb=a.step(),b.step()
        assert {k:v for k,v in pa.metrics.items() if not k.startswith("technology_")}==pb.metrics
        assert a.rng.bit_generator.state==b.rng.bit_generator.state
    assert a.state.total_money()==b.state.total_money()

def test_independent_release_audit_and_compatibility():
    c=config(releases=[release("publication",0,"process@1")],labor_participation=1)
    sim=Simulation(c);s=sim.state;slot=next(i*c.firms_per_sector for i,x in enumerate(c.sectors) if x.name=="goods")
    assert compatibility(s,c,slot,"process@1")=="unavailable"
    opening=deepcopy(s);events=advance(s,c);audit(opening,s,events,c)
    assert compatibility(s,c,slot,"process@1")=="compatible"
    with pytest.raises(AssertionError):audit(opening,s,[dict(events[0],status="already_known")],c)
    s.step=1;s.technology.available["process@1"]=99
    with pytest.raises(ValueError):s.technology.validate(s,c)
