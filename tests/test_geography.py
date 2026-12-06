from dataclasses import replace
from copy import deepcopy
import pytest
from civitas.engine import Simulation
from civitas.geography import advance,audit
from civitas.persistence import checkpoint_save,checkpoint_load
from test_demography import scenario

def config(**extra):
    raw=dict(version=1,capacities=[4,4],initial_regions=[0,0,1,1],
        cost_cents_per_person=25,resource_units_per_person=3,
        moves=[dict(step=0,household=0,destination=1)])
    raw.update(extra);return raw

def test_move_and_replay(tmp_path):
    c=scenario(market_regions=2,geography=config())
    s=Simulation(c)
    p=s.step()
    assert p.metrics["population_by_region"]=={"0":1,"1":3}
    assert p.metrics["migration_people"]==1 and p.metrics["migration_travel_cents"]==25
    assert p.metrics["migration_resource_units"]==3 and p.metrics["resource_discrepancy_units"]==0
    assert s.state.demography.regions==[1,0,1,1]
    path=tmp_path/"spatial.npz";checkpoint_save(path,c,s.state,s.rng.bit_generator.state)
    cfg,st,rng=checkpoint_load(path);other=Simulation(cfg,state=st,rng_state=rng)
    assert s.step().metrics==other.step().metrics
    assert s.state.total_money()==s.state.initial_total_money

@pytest.mark.parametrize("options,reason",[(dict(routes=[]),"restricted"),(dict(capacities=[2,2]),"capacity"),(dict(cost_cents_per_person=2000),"unfunded"),(dict(resource_units_per_person=10**9),"resource"),(dict(move_limit_people=0),"quota")])
def test_denial(options,reason):
    s=Simulation(scenario(market_regions=2,geography=config(**options)))
    p=s.step()
    assert p.migration_transactions[0]["status"]==reason
    assert p.metrics["population_by_region"]=={"0":2,"1":2}
    assert p.metrics["migration_travel_cents"]==0

def test_independent_movement_audit():
    c=scenario(market_regions=2,geography=config())
    s=Simulation(c);before=deepcopy(s.state);events=advance(s.state,c)
    audit(before,s.state,events,c)
    events[0]["resource_units"]+=1
    with pytest.raises(AssertionError):audit(before,s.state,events,c)

def test_region_capacity_rejects_overcrowded_birth():
    c=scenario([dict(step=0,kind="birth",household=0)],market_regions=2,geography=config(capacities=[2,2],moves=[]))
    s=Simulation(c)
    with pytest.raises(ValueError):s.step()
    assert s.state.step==0 and len(s.state.demography.birth_steps)==4
