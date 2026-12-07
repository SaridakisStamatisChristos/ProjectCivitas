from dataclasses import replace
import pytest
from research.run_e7_price_sensitivity import build,basket_index,verify_price_transition

def test_e7_matched_openings():
    sims=[build(42,k) for k in ("fixed","adaptive","guarded")]
    assert len({h for _,h in sims})==1
    assert len({str(s.rng.bit_generator.state) for s,_ in sims})==1
    cfg=[]
    for sim,_ in sims:
        c=sim.scenario.to_dict()
        for k in ("price_adjustment","price_update_rule"):
            c.pop(k)
        cfg.append(c)
    assert cfg[0]==cfg[1]==cfg[2]

def test_e7_basket():
    assert basket_index([10,20],[10,20],[1,.5])==1
    assert basket_index([20,40],[10,20],[1,.5])==2
    assert basket_index([10,40],[10,20],[1,.5])==1.5

@pytest.mark.parametrize("p,b,w", [([],[],[]),([1],[0],[1]),([float("nan")],[1],[1]),([1],[1],[0]),([1],[1],[-1]),([1,2],[1],[1])])
def test_e7_invalid_basket(p,b,w):
    with pytest.raises(ValueError):
        basket_index(p,b,w)

def test_e7_price_oracle():
    verify_price_transition("fixed",[100],[100],[0])
    verify_price_transition("guarded",[100],[102],[102,0,0,0])
    with pytest.raises(AssertionError):
        verify_price_transition("fixed",[100],[101],[100])
    with pytest.raises(AssertionError):
        verify_price_transition("guarded",[100],[102],[101,0,0,0])
    with pytest.raises(AssertionError):
        verify_price_transition("adaptive",[100],[110],[1000])
    with pytest.raises(ValueError):
        build(42,"invalid")

def test_e7_actual_small_transition():
    from civitas.engine import Simulation
    sim,_=build(42,"guarded")
    c=replace(sim.scenario,population=100)
    for arm,rule,rate in (("fixed","inventory",0.0),("guarded","affordability_guard",.02)):
        a=Simulation(replace(c,price_update_rule=rule,price_adjustment=rate))
        for _ in range(8):
            old=a.state.prices.copy()
            a.step()
            verify_price_transition(arm,old,a.state.prices,a.state.household_cash)
