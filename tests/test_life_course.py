from dataclasses import replace
from copy import deepcopy
import numpy as np
import pytest
from civitas.engine import Simulation
from civitas.persistence import checkpoint_save,checkpoint_load
from civitas.life_course import demand,advance,audit
from test_demography import scenario

def config(**extra):
    raw=dict(version=1,retirement_age_years=65,needs_bps={"child":{"food":5000},"older":{"food":20000}},
        education=dict(capacity=1,tuition_cents=100,skill_gain_bps=2500,
        sessions=[dict(step=0,person=1,sector="food"),dict(step=0,person=2,sector="food")]))
    raw.update(extra);return raw

def test_age_needs_education_and_resume(tmp_path):
    c=scenario(labor_participation=1,demography=dict(version=1,periods_per_year=1,initial_age_years=[10,20,30,70]),life_course=config())
    s=Simulation(c)
    assert s.state.participation.tolist()==[False,True,True,False]
    assert demand(s.state,c)[0].tolist()==[.5,1,1,1]
    old=s.state.skills[1,0];p=s.step()
    assert p.metrics["education_completed"]==1 and p.metrics["education_capacity_denied"]==1
    assert p.metrics["education_tuition_cents"]==100
    assert s.state.skills[1,0]==old+.25 and s.state.last_employment[1]==-1
    assert s.state.total_money()==s.state.initial_total_money
    path=tmp_path/"education.npz";checkpoint_save(path,c,s.state,s.rng.bit_generator.state)
    cfg,st,rng=checkpoint_load(path);other=Simulation(cfg,state=st,rng_state=rng)
    assert s.step().metrics==other.step().metrics
    assert s.state.participation[1]

def test_funding_and_audit():
    c=scenario(initial_household_cash_cents=0,life_course=config())
    s=Simulation(c);before=deepcopy(s.state);events=advance(s.state,c)
    audit(before,s.state,events,c)
    assert all(e["status"]=="unfunded" for e in events)
    bad=deepcopy(events);bad[0]["cents"]=1
    with pytest.raises(AssertionError):audit(before,s.state,bad,c)
    assert np.array_equal(before.skills,s.state.skills)

def test_invalid_education():
    with pytest.raises(ValueError):Simulation(scenario(demography=None,life_course=config()))
    raw=config();raw["education"]["sessions"]*=2
    with pytest.raises(ValueError):Simulation(scenario(life_course=raw))
