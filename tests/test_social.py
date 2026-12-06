from copy import deepcopy
from dataclasses import replace
import pytest
import numpy as np
from civitas.model import Scenario
from civitas.engine import Simulation
from civitas.persistence import checkpoint_save,checkpoint_load
from civitas.social import advance,audit,referrals,audit_referrals

def link(id,step,a,b,action="add"):
    return dict(id=id,step=step,action=action,a=a,b=b)

def config(**kw):
    return dict(version=1,topology="ring",scope="global",initial_neighbors=1,max_degree=4,max_edges=1000,events=[],sharing="none")|kw

def world(social=None,demography=None,**kw):
    args=dict(name="social",population=8,household_size=1,demography=dict(version=1,events=[]) if demography is None else demography,social=config() if social is None else social,transaction_trace=True)
    args.update(kw);return Scenario(**args)

def test_graph_replay_death_and_birth(tmp_path):
    c=world(config(events=[link("birth_link",1,2,8),link("no_dead",1,0,3)]),demography=dict(version=1,events=[dict(step=1,kind="death",person=0),dict(step=1,kind="birth",household=2)]))
    s=Simulation(c);s.step();assert s.state.social.edges[0]==[0,1]
    path=tmp_path/"social.npz";checkpoint_save(path,c,s.state,s.rng.bit_generator.state)
    cfg,st,rng=checkpoint_load(path);other=Simulation(cfg,state=st,rng_state=rng)
    a,b=s.step(),other.step();assert a.metrics==b.metrics and a.social_transactions==b.social_transactions
    assert [r["status"] for r in a.social_transactions]==["removed","removed","added","denied"]
    assert [2,8] in s.state.social.edges and all(0 not in e for e in s.state.social.edges)
    checkpoint_save(path,c,s.state,s.rng.bit_generator.state);cfg,st,rng=checkpoint_load(path)
    st.social.edges.append([0,2])
    with pytest.raises(ValueError):st.social.validate(st,cfg)

def test_regional_prune():
    c=world(config(scope="regional"),market_regions=2,geography=dict(version=1,capacities=[10,10],moves=[dict(step=0,household=0,destination=1)]))
    s=Simulation(c);p=s.step()
    assert p.metrics["social_links_removed"]==2
    assert all(0 not in e for e in s.state.social.edges)
    assert all(r["reason"]=="migration" for r in p.social_transactions)

def test_degree_bounds_and_independent_audit():
    c=world(config(max_degree=2,events=[link("a",0,0,2),link("b",0,0,1,"remove"),link("c",0,0,2)]))
    s=Simulation(c).state;before=deepcopy(s)
    events=advance(s,c);audit(before,s,events,c)
    assert [e["status"] for e in events]==["denied","removed","denied"]
    assert events[0]["reason"]=="degree" and events[2]["reason"]=="degree"
    bad=deepcopy(events);bad[0]["reason"]="capacity"
    with pytest.raises(AssertionError):audit(before,s,bad,c)

def test_peer_referral_actual_quote_substitution():
    c=world(config(sharing="peer_quotes"),buyer_price_information="two_quotes",firms_per_sector=4,initial_household_cash_cents=100000,labor_participation=1)
    s=Simulation(c);s.state.skills.fill(1);s.step()
    # Synthetic previous-period employment fixture; valid active firm indices.
    s.state.last_employment[:]=3
    offers=referrals(s.state,c);audit_referrals(s.state,c,offers)
    assert offers[(0,0)][2]==3
    p=s.step()
    assert p.metrics["social_peer_quotes"]>0
    assert all(e["firm"]==3 and e["sector"]=="food" for e in p.social_transactions if e["kind"]=="peer_quote")
    assert s.state.total_money()==s.state.initial_total_money

def test_social_zero_sharing_preserves_baseline():
    c=world();a,b=Simulation(c),Simulation(replace(c,social=None))
    for _ in range(3):
        x,y=a.step(),b.step()
        assert {k:v for k,v in x.metrics.items() if not k.startswith("social_")}==y.metrics
        assert a.rng.bit_generator.state==b.rng.bit_generator.state

def test_sparse_scale_and_reproducibility():
    c=world(config(topology="seeded_ring",max_edges=20000),population=10000,household_size=4,transaction_trace=False)
    a,b=Simulation(c),Simulation(c)
    assert len(a.state.social.edges)==10000 and a.state.social.edges==b.state.social.edges
    a.state.social.validate(a.state,c)
    assert a.rng.bit_generator.state==b.rng.bit_generator.state

def test_bad_graph_config():
    with pytest.raises(ValueError):Simulation(world(config(max_edges=1)))
    with pytest.raises(ValueError):Simulation(world(config(events=[link("self",0,1,1)])))
