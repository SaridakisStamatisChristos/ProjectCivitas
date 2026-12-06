from copy import deepcopy
import pytest
from civitas.engine import Simulation
from civitas.public_services import advance,audit
from civitas.persistence import checkpoint_save,checkpoint_load
from test_demography import scenario
from test_geography import config as spatial

def config(**extra):
    raw=dict(version=1,housing=dict(slots=[1,1],rent_cents=[100,100]),
        services=[dict(name="health",sector="services",capacity=[2,2],cost_cents=60,resource_units=3,budget_cents=120),
                  dict(name="education",sector="services",capacity=[1,1],cost_cents=30,resource_units=2,budget_cents=30)])
    raw.update(extra);return raw

def world(**extra):
    return scenario(market_regions=2,geography=spatial(moves=[]),public_services=config(**extra))

def test_housing_and_services(tmp_path):
    c=world();s=Simulation(c);p=s.step()
    assert p.metrics["housing_occupied"]==2 and p.metrics["housing_unserved"]==2
    assert p.metrics["housing_rent_cents"]==200
    assert p.metrics["public_service_sessions"]=={"health":2,"education":1}
    assert p.metrics["public_service_spending_cents"]==150
    assert p.metrics["public_service_resource_units"]==8
    assert p.metrics["resource_discrepancy_units"]==p.metrics["money_discrepancy_cents"]==0
    assert s.state.total_money()==s.state.initial_total_money
    path=tmp_path/"services.npz";checkpoint_save(path,c,s.state,s.rng.bit_generator.state)
    cfg,st,rng=checkpoint_load(path);other=Simulation(cfg,state=st,rng_state=rng)
    assert s.step().metrics==other.step().metrics

def test_zero_budget_and_independent_audit():
    c=world(housing=None);s=Simulation(c);before=deepcopy(s.state);events=advance(s.state,c)
    assert all(e["status"]=="unfunded" for e in events)
    audit(before,s.state,events,c)
    bad=deepcopy(events);bad[0]["status"]="delivered"
    with pytest.raises(AssertionError):audit(before,s.state,bad,c)

def test_physical_capacity_and_affordability():
    c=world(housing=dict(slots=[4,4],rent_cents=[2000,2000]));s=Simulation(c)
    p=s.step();assert p.metrics["housing_occupied"]==0
    assert p.metrics["public_service_spending_cents"]==0

def test_invalid_service():
    c=scenario(public_services=config())
    with pytest.raises(ValueError):Simulation(c)
