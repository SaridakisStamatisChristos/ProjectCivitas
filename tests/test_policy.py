from copy import deepcopy
from dataclasses import replace
import pytest
from civitas.engine import Simulation
from civitas.policy import advance,audit,effective
from civitas.persistence import checkpoint_save,checkpoint_load
from test_governance import world,charter,proposal
from test_elections import ballot,voting
from test_fiscal import config as fiscal_config
from test_public_services import config as services_config
from test_geography import config as spatial

def choice(kind,**fields):
    return proposal(options={"keep":{"kind":"none"},"change":{"kind":kind,**fields}},voting=voting("plurality",[ballot(0,"change")]))

def governed(*proposals,authority=None,**kwargs):
    if authority is None:authority=["tax_rate_bps","redistribution_bps","transfer_recipient_bps","transfer_budget_cents","service_budget_cents","project"]
    c=world(bodies=[charter(authority=authority)],proposals=list(proposals),**kwargs)
    return replace(c,governance=dict(c.governance,enactment=True))

def test_prospective_tax_and_replay(tmp_path):
    c=governed(choice("tax_rate_bps",value=2000),labor_participation=1,redistribution_share=0)
    s=Simulation(c)
    assert s.step().metrics["government_tax_revenue_cents"]==0
    assert s.step().metrics["government_tax_revenue_cents"]==0
    path=tmp_path/"policy.npz";checkpoint_save(path,c,s.state,s.rng.bit_generator.state)
    cfg,st,rng=checkpoint_load(path);other=Simulation(cfg,state=st,rng_state=rng)
    a,b=s.step(),other.step();assert a.metrics==b.metrics and a.governance_transactions==b.governance_transactions
    assert a.metrics["institution_effective_tax_rate_bps"]==2000
    wages=[t["cents"] for t in a.transactions if t["reason"]=="wages"]
    assert a.metrics["household_gross_wages_cents"]==sum(wages)
    assert a.metrics["government_tax_revenue_cents"]>0
    assert a.metrics["money_discrepancy_cents"]==0 and c.tax_rate==0
    assert s.step().metrics["institution_effective_tax_rate_bps"]==2000
    checkpoint_save(path,c,s.state,s.rng.bit_generator.state);cfg,st,rng=checkpoint_load(path)
    assert effective(st,cfg)[0].tax_rate==0.2
    st.governance.records["tax"]["enactment"]["action"]["value"]=1
    with pytest.raises(ValueError):st.governance.validate(st,cfg)

def test_project_funded_unfunded_and_resource():
    project=choice("project",region=0,sector="goods",cents=50,resource_units=3,units=2)
    c=governed(project);s=Simulation(c);s.run(2)
    before=deepcopy(s.state);events=advance(s.state,c)
    assert events[0]["reason"]=="unfunded";audit(before,s.state,events,c)
    # Fund with existing currency, never create it.
    s.state=before;s.state.transfer("household",0,"government",0,100,"test_funding")
    before=deepcopy(s.state);events=advance(s.state,c);audit(before,s.state,events,c)
    e=events[0];assert e["status"]=="executed" and e["cents"]==50 and e["units"]==2
    assert s.state.resource==before.resource-3 and s.state.gov_cash==before.gov_cash-50
    bad=deepcopy(events);bad[0]["provider"]+=1
    with pytest.raises(AssertionError):audit(before,s.state,bad,c)
    s.state=before;s.state.resource=2;s.state.cumulative_resource_extracted=s.state.initial_resource+s.state.cumulative_resource_regenerated-2
    before=deepcopy(s.state);events=advance(s.state,c);assert events[0]["reason"]=="resource";audit(before,s.state,events,c)

def test_public_project_through_engine():
    c=governed(choice("project",region=0,sector="goods",cents=50,resource_units=3,units=2))
    s=Simulation(c);s.run(2);s.state.transfer("household",0,"government",0,100,"test_funding")
    a=s.step();assert a.metrics["institution_projects_executed"]==1 and a.metrics["institution_project_spending_cents"]==50
    assert a.metrics["money_discrepancy_cents"]==a.metrics["resource_discrepancy_units"]==0
    assert s.step().metrics["institution_projects_executed"]==0

def test_closed_institution_cannot_enact():
    c=governed(choice("tax_rate_bps",value=1000))
    c=replace(c,governance=dict(c.governance,institutions=[charter(close_step=2)]))
    s=Simulation(c);s.run(2);p=s.step()
    assert p.governance_transactions[-1]["reason"]=="institution_closed"
    assert p.metrics["institution_effective_tax_rate_bps"] is None

def test_budget_appropriation_real_execution():
    c=governed(choice("transfer_budget_cents",value=100),fiscal=fiscal_config(budget=0))
    s=Simulation(c);s.run(2);s.state.transfer("household",0,"government",0,120,"test_funding")
    p=s.step();assert p.metrics["fiscal_transfer_cents"]==100
    assert p.metrics["money_discrepancy_cents"]==0
    assert effective(s.state,c)[0].fiscal["transfer_budget_cents"]==100 and c.fiscal["transfer_budget_cents"]==0

def test_service_appropriation_controls_actual_sessions():
    c=governed(choice("service_budget_cents",service="health",value=0),market_regions=2,geography=spatial(moves=[]),public_services=services_config())
    s=Simulation(c);s.run(2);p=s.step()
    assert p.metrics["public_service_sessions"]["health"]==0
    assert all(x["cents"]==0 for x in p.service_transactions if x.get("service")=="health")
    assert c.public_services["services"][0]["budget_cents"]==120

def test_same_period_conflict_order():
    p=choice("tax_rate_bps",value=1000);q=choice("tax_rate_bps",value=2000);q["id"]="z"
    c=governed(q,p);s=Simulation(c);s.run(3)
    assert effective(s.state,c)[1]["tax_rate_bps"]==2000

def test_zero_recipient_policy_and_unfunded_appropriation():
    c=governed(choice("transfer_recipient_bps",value=0),tax_rate=0.2,labor_participation=1)
    s=Simulation(c);s.run(2);p=s.step()
    assert p.metrics["government_transfer_cents"]==0
    c=governed(choice("transfer_budget_cents",value=100),fiscal=fiscal_config(budget=0))
    s=Simulation(c);s.run(2);p=s.step()
    assert p.metrics["fiscal_transfer_cents"]==0 and p.metrics["fiscal_budget_shortfall_cents"]==100
