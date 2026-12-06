from copy import deepcopy
from dataclasses import replace
import pytest
from civitas.engine import Simulation
from civitas.model import Scenario
from civitas.society_genesis import default_society_plan
from civitas.world_genesis import resolve_plan,write_world,verify_world,state_fingerprint,default_plan
from civitas.persistence import checkpoint_save,checkpoint_load
from civitas.orchestration import Phase,phase_order,ORDER,PhaseTrace

@pytest.mark.parametrize("mode",["configured","hybrid","randomized"])
def test_integrated_genesis_modes_and_replay(mode,tmp_path):
    plan=default_society_plan(mode=mode,seed=101,population=24)
    c=resolve_plan(plan);assert c.world_genesis["schema_version"]==2
    a,b=Simulation(c),Simulation(resolve_plan(plan))
    assert state_fingerprint(a.state)==state_fingerprint(b.state)
    assert a.rng.bit_generator.state==b.rng.bit_generator.state
    for _ in range(3):
        p,q=a.step(),b.step();assert p.metrics==q.metrics and p.orchestration_events==q.orchestration_events
        assert tuple(e["phase"] for e in p.orchestration_events)==ORDER
    file=tmp_path/"integrated.npz";checkpoint_save(file,c,a.state,a.rng.bit_generator.state)
    cfg,st,rng=checkpoint_load(file);b=Simulation(cfg,state=st,rng_state=rng)
    for _ in range(4):
        p,q=a.step(),b.step();assert p.metrics==q.metrics and p.orchestration_events==q.orchestration_events
    assert a.state.total_money()==a.state.initial_total_money
    path=tmp_path/"world";write_world(path,plan)
    assert verify_world(path)["verified"]

def test_bundle_tamper_and_invalid_alternative():
    p=default_society_plan(mode="configured",population=24);c=resolve_plan(p)
    raw=c.to_dict();raw["social"]["max_degree"]=8
    with pytest.raises(ValueError):Scenario.from_dict(raw)
    p["societies"]["alternatives"][1]["overrides"]["social"]["max_degree"]=1
    with pytest.raises(ValueError):resolve_plan(p)

def test_scheduler_rejects_cycles_order_and_bad_dates():
    with pytest.raises(ValueError):phase_order((Phase("a",("b",),"kind"),Phase("b",("a",),"kind")))
    c=resolve_plan(default_society_plan(mode="configured",population=24));trace=PhaseTrace(c,0)
    with pytest.raises(AssertionError):trace.record("migration",True,[])
    with pytest.raises(AssertionError):trace.record("demography",True,[dict(kind="birth",at_step=3)])

def test_legacy_genesis_unchanged_phase_surface():
    c=resolve_plan(default_plan(mode="configured",population=24))
    assert c.world_genesis["schema_version"]==1
    assert Simulation(c).step().orchestration_events==[]
