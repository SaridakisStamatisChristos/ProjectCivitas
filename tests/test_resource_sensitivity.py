import pytest
from research.run_resource_sensitivity import build, screen, verify_resource

def test_e5_only_resources_change():
    a,ha=build(42,1)
    b,hb=build(42,100)
    assert ha==hb
    assert a.state.initial_total_money==b.state.initial_total_money
    assert a.state.resource*100==b.state.resource
    assert a.scenario.resource_capacity*100==b.scenario.resource_capacity
    assert a.rng.bit_generator.state==b.rng.bit_generator.state

@pytest.mark.parametrize("seed,multiplier", [(42,0),(42,-1),(42,True),(42,2),(999,1)])
def test_e5_invalid_factors(seed,multiplier):
    with pytest.raises(ValueError):
        build(seed,multiplier)

def test_e5_independent_resource_oracle():
    verify_resource(300000,dict(resource_regenerated=3750,resource_extracted=10000,resource_stock=293750),600000)
    verify_resource(0,dict(resource_regenerated=0,resource_extracted=0,resource_stock=0),600000)
    with pytest.raises(AssertionError):
        verify_resource(300000,dict(resource_regenerated=3750,resource_extracted=10000,resource_stock=293751),600000)
    with pytest.raises(AssertionError):
        verify_resource(300000,dict(resource_regenerated=3751,resource_extracted=10000,resource_stock=293751),600000)
    with pytest.raises(AssertionError):
        verify_resource(0,dict(resource_regenerated=1,resource_extracted=0,resource_stock=1),600000)

def row(e,p):
    return dict(employment_rate=e,production_units=p,consumption_units=p)

def test_e5_economic_failure_not_exception():
    result,_=screen([row(.8,100)]*30+[row(0,0)]*30)
    assert not result["survival_screen"] and not result["rolling_employment_gate"]

def test_e5_rolling_gate_rejects_recovered_collapse():
    result,_=screen([row(.8,100)]*30+[row(0,0)]*30+[row(.8,100)]*30)
    assert result["survival_screen"] and not result["rolling_employment_gate"]

def test_e5_zero_denominator_not_pass():
    result,_=screen([row(0,0)]*30+[row(.8,100)]*30)
    assert not result["survival_screen"] and result["ratios"]["production_units"] is None
