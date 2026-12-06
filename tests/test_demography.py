from dataclasses import replace
from copy import deepcopy
import numpy as np
import pytest
from civitas.model import Scenario
from civitas.engine import Simulation
from civitas.persistence import checkpoint_save, checkpoint_load
from civitas.demography import advance
from civitas.demography_audit import audit
from test_banking import bank_world
from test_fiscal import config

def scenario(events=(),**kwargs):
    args=dict(name="demography",population=4,household_size=1,initial_household_cash_cents=1000,
              labor_participation=0,dividend_share=0,transaction_trace=True,
              demography=dict(version=1,periods_per_year=1,events=list(events)))
    args.update(kwargs)
    return Scenario(**args)

def test_birth_death_formation_replay(tmp_path):
    c=scenario([dict(step=0,kind="birth",household=0),dict(step=1,kind="formation",person=4,endowment_cents=20),
                dict(step=2,kind="death",person=0)])
    s=Simulation(c)
    p=s.step();assert p.metrics["population"]==5 and p.metrics["demography_births"]==1
    assert s.state.household_of_agent.tolist()==[0,1,2,3,0]
    assert not s.state.participation[4]
    p=s.step();assert p.metrics["households"]==5 and p.metrics["demography_formations"]==1
    assert s.state.household_of_agent[4]==4
    path=tmp_path/"d.npz";checkpoint_save(path,c,s.state,s.rng.bit_generator.state)
    cfg,st,rng=checkpoint_load(path);other=Simulation(cfg,state=st,rng_state=rng)
    p=s.step();q=other.step()
    assert p.metrics==q.metrics and p.demographic_transactions==q.demographic_transactions
    assert s.state.demography.to_dict()==other.state.demography.to_dict()
    assert p.metrics["population"]==4 and p.metrics["demography_estates"]==1
    assert s.state.demography.heirs[0]==1
    assert s.state.total_money()==s.state.initial_total_money

def test_all_dead_and_zero_population():
    s=Simulation(scenario([dict(step=0,kind="death",person=i) for i in range(4)]))
    initial=sum(s.state.household_cash)
    p=s.step()
    assert p.metrics["population"]==p.metrics["households"]==0
    assert p.metrics["labor_participation_rate"] is None
    assert s.state.gov_cash==initial
    assert s.state.total_money()==s.state.initial_total_money
    assert s.state.demography.heirs==[1,2,3,-1]
    assert s.step().metrics["population"]==0
    z=Simulation(scenario(population=0))
    assert z.step().metrics["households"]==0

def test_invalid_event_atomic():
    s=Simulation(scenario([dict(step=0,kind="birth",household=0),dict(step=0,kind="formation",person=4,endowment_cents=1000000)]))
    before=deepcopy(s.state);rng=deepcopy(s.rng.bit_generator.state)
    with pytest.raises(ValueError):s.step()
    assert s.state.demography==before.demography
    assert np.array_equal(s.state.household_cash,before.household_cash)
    assert np.array_equal(s.state.household_of_agent,before.household_of_agent)
    assert s.rng.bit_generator.state==rng and s.state.step==0

def test_estate_audit_rejects_misdirected_payment():
    c=scenario([dict(step=0,kind="death",person=0)])
    s=Simulation(c);before=deepcopy(s.state);events=advance(s.state,c)
    audit(before,s.state,events,c)
    bad=deepcopy(events);next(e for e in bad if e["kind"]=="cash")["destination_id"]=2
    with pytest.raises(AssertionError):audit(before,s.state,bad,c)
    assert before.firm_owner_households[0].tolist()==s.state.firm_owner_households[0].tolist()

def test_bank_and_bond_estate_titles(tmp_path):
    c=replace(bank_world(deposit_share_bps=1000).scenario,fiscal=config(budget=0),
              demography=dict(version=1,events=[dict(step=1,kind="death",person=0)]))
    s=Simulation(c)
    s.state.transfer("household",0,"savings",0,100,"opening_savings")
    s.step();assert s.state.fiscal.bonds[0].holder==0
    deposit=s.state.bank.deposits[0];assert deposit>0
    s.step()
    assert s.state.demography.heirs[0] is not None
    assert s.state.bank.deposits[0]==deposit
    assert s.state.fiscal.bonds[0].holder==0
    path=tmp_path/"estate.npz";checkpoint_save(path,c,s.state,s.rng.bit_generator.state)
    cc,st,rng=checkpoint_load(path);other=Simulation(cc,state=st,rng_state=rng)
    assert s.step().metrics==other.step().metrics
    assert s.state.total_money()==s.state.initial_total_money

@pytest.mark.parametrize("raw",[dict(version=True),dict(version=1,periods_per_year=0),dict(version=1,events=[dict(step=2,kind="death",person=0),dict(step=1,kind="birth",household=0)])])
def test_config_invalid(raw):
    with pytest.raises(ValueError):Simulation(scenario(demography=raw))

def test_estate_retains_bilateral_principal():
    from test_interest_credit import world, fund
    c=replace(world().scenario,demography=dict(version=1,events=[dict(step=0,kind="death",person=0)]))
    s=Simulation(c);fund(s,100)
    before=deepcopy(s.state);events=advance(s.state,c)
    audit(before,s.state,events,c)
    assert s.state.household_loan_assets_cents[0]==100
    assert s.state.loans[0].lender_household==0
    assert s.state.demography.heirs[0]==1

def test_age_and_identity_in_initial_fingerprint():
    from civitas.world_genesis import state_fingerprint
    a=scenario(demography=dict(version=1,initial_age_years=30))
    b=replace(a,demography=dict(version=1,initial_age_years=31))
    assert state_fingerprint(Simulation(a).state)!=state_fingerprint(Simulation(b).state)

def test_endowment_source_tampering():
    c=scenario([dict(step=0,kind="formation",person=0,endowment_cents=20)])
    s=Simulation(c);before=deepcopy(s.state);events=advance(s.state,c)
    audit(before,s.state,events,c)
    bad=deepcopy(events);next(e for e in bad if e["kind"]=="cash" and e["reason"]=="household_endowment")["source_id"]=1
    with pytest.raises(AssertionError):audit(before,s.state,bad,c)
