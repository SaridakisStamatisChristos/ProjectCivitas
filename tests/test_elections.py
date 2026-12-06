from copy import deepcopy
import pytest
from civitas.elections import decide,independent
from civitas.engine import Simulation
from civitas.governance import advance,audit
from civitas.persistence import checkpoint_save,checkpoint_load
from test_governance import world,charter,proposal

def ballot(person,*ranking):return dict(person=person,ranking=list(ranking))
def voting(method,ballots,seats=None):return dict(method=method,ballots=ballots,seats=seats)
def poll(method,ballots,seats=None):
    return dict(options={"a":{},"b":{},"c":{}},voting=voting(method,ballots,seats))

@pytest.mark.parametrize("method,seats,winner", [("plurality",None,"a"),("runoff",None,"b"),("proportional",5,None),("proportional",3,None)])
def test_hand_count(method,seats,winner):
    p=poll(method,[ballot(0,"a"),ballot(1,"a"),ballot(2,"b"),ballot(3,"c","b"),ballot(4,"b")],seats)
    # 2 a, 2 b, 1 c: lexical plurality; runoff 2 a, 3 b.
    r,ids=decide(p,list(range(6)))
    assert (r,ids)==independent(p,list(range(6)))
    assert r["first"]=={"a":2,"b":2,"c":1} and r["turnout"]==5 and r["abstentions"]==1
    # 3-seat largest remainder allocates 1 each, not a majority.
    if method=="proportional" and seats==3:assert r["seats"]=={"a":1,"b":1,"c":1} and r["winner"] is None
    else:assert r["winner"]==winner
    if method=="proportional" and seats==5:assert r["seats"]=={"a":2,"b":2,"c":1}

def test_empty_and_ties():
    p=poll("runoff",[ballot(0,"b"),ballot(1,"a"),ballot(2),ballot(99,"c")])
    r,_=decide(p,[0,1,2]);assert r["winner"]=="a" and r["abstentions"]==1 and r["runoff"]=={"a":1,"b":1}
    r,_=decide(p,[]);assert r["winner"] is None and r["turnout"]==0 and r["eligible"]==0
    p=poll("proportional",[ballot(0,"a"),ballot(1,"b")],1)
    r,_=decide(p,[0,1]);assert r["seats"]=={"a":1,"b":0,"c":0} and r["winner"]=="a"

def test_election_eligibility_and_replay(tmp_path):
    p=proposal(voting=voting("runoff",[ballot(0,"change"),ballot(1,"keep"),ballot(2,"keep"),ballot(3),ballot(99,"keep")]))
    c=world(proposals=[p],demography=dict(version=1,initial_age_years=[30,30,10,30],events=[dict(step=1,kind="death",person=1)]))
    s=Simulation(c);s.step()
    file=tmp_path/"before.npz";checkpoint_save(file,c,s.state,s.rng.bit_generator.state)
    cfg,st,rng=checkpoint_load(file);other=Simulation(cfg,state=st,rng_state=rng)
    a,b=s.step(),other.step();assert a.metrics==b.metrics and a.governance_transactions==b.governance_transactions
    e=a.governance_transactions[-1];assert e["eligible"]==2 and e["turnout"]==1 and e["winner"]=="change"
    assert s.state.governance.records["tax"]["status"]=="decided"
    checkpoint_save(file,c,s.state,s.rng.bit_generator.state);cfg,st,rng=checkpoint_load(file)
    assert st.governance.records==s.state.governance.records
    st.governance.records["tax"]["election"]["first"]["change"]=9
    with pytest.raises(ValueError):st.governance.validate(st,c)

def test_closed_charter_at_election():
    c=world(bodies=[charter(close_step=1)],proposals=[proposal(voting=voting("plurality",[ballot(0,"change")]))])
    s=Simulation(c);s.step();e=s.step().governance_transactions[-1]
    assert e["eligible"]==0 and e["winner"] is None and s.state.governance.records["tax"]["status"]=="no_decision"

@pytest.mark.parametrize("v",[voting("plurality",[ballot(0,"keep"),ballot(0,"change")]),voting("unknown",[]),voting("runoff",[ballot(0,"absent")]),voting("proportional",[],0),voting("plurality",[],1)])
def test_bad_ballots(v):
    with pytest.raises(ValueError):Simulation(world(proposals=[proposal(voting=v)]))

def test_independent_replay_rejects_modified_result():
    c=world(proposals=[proposal(voting=voting("plurality",[ballot(0,"change")]))]);s=Simulation(c);s.step()
    before=deepcopy(s.state);events=advance(s.state,c);audit(before,s.state,events,c)
    events[-1]["winner"]="keep"
    with pytest.raises(AssertionError):audit(before,s.state,events,c)
