from copy import deepcopy
import pytest
from civitas.engine import Simulation
from civitas.persistence import checkpoint_save,checkpoint_load
from civitas.governance import advance,audit,members
from test_demography import scenario

def charter(**changes):
    return dict(id="assembly",version=1,region=None,open_step=0,close_step=None,minimum_age_years=18,authority=["tax_rate_bps"],submitters=None)|changes

def proposal(**changes):
    return dict(id="tax",institution="assembly",proposer=0,submit_step=0,election_step=1,effective_step=2,options={"keep":{"kind":"none"},"change":{"kind":"tax_rate_bps","value":2000}})|changes

def world(bodies=None,proposals=None,**changes):
    return scenario(governance=dict(version=1,institutions=[charter()] if bodies is None else bodies,proposals=[proposal()] if proposals is None else proposals),**changes)

def test_charter_lifecycle_and_replay(tmp_path):
    c=world(bodies=[charter(close_step=3)])
    s=Simulation(c)
    p=s.step()
    assert [e["kind"] for e in p.governance_transactions]==["institution","proposal"]
    assert s.state.governance.records["tax"]["status"]=="pending"
    assert c.tax_rate==0
    file=tmp_path/"institution.npz";checkpoint_save(file,c,s.state,s.rng.bit_generator.state)
    cfg,st,rng=checkpoint_load(file)
    other=Simulation(cfg,state=st,rng_state=rng)
    for _ in range(3):
        a,b=s.step(),other.step();assert a.metrics==b.metrics and a.governance_transactions==b.governance_transactions
    assert a.governance_transactions==[dict(kind="institution",institution="assembly",status="closed",at_step=3)]

@pytest.mark.parametrize("body,p,reason",[
    (charter(open_step=1),proposal(),"institution_closed"),
    (charter(),proposal(proposer=99),"not_member"),
    (charter(submitters=[1]),proposal(),"no_submission_right"),
    (charter(authority=[]),proposal(),"outside_authority"),
    (charter(region=0,authority=["project"]),proposal(options={"keep":{"kind":"none"},"change":{"kind":"project","region":1,"sector":"goods","cents":10,"resource_units":1,"units":1}}),"outside_jurisdiction")])
def test_rights(body,p,reason):
    c=world(bodies=[body],proposals=[p],market_regions=2)
    s=Simulation(c);r=s.step()
    assert r.governance_transactions[-1]["reason"]==reason

def test_age_and_death_exclusion():
    c=world(demography=dict(version=1,initial_age_years=[10,30,30,30],events=[dict(step=0,kind="death",person=1)]))
    s=Simulation(c);p=s.step()
    assert members(s.state,c,c.governance["institutions"][0])==[2,3]
    assert p.governance_transactions[-1]["reason"]=="not_member"

@pytest.mark.parametrize("p",[proposal(effective_step=1),proposal(options={"keep":{"kind":"none"},"change":{"kind":"initial_total_money","value":5}}),proposal(options={"keep":{"kind":"none"},"change":{"kind":"tax_rate_bps","value":10001}})])
def test_immutable_boundary(p):
    with pytest.raises(ValueError):Simulation(world(proposals=[p]))

def test_independent_authority_replay():
    c=world();s=Simulation(c);before=deepcopy(s.state);events=advance(s.state,c)
    audit(before,s.state,events,c)
    bad=deepcopy(events);bad[-1]["proposer"]=2
    with pytest.raises(AssertionError):audit(before,s.state,bad,c)
