from dataclasses import replace
from copy import deepcopy
from fractions import Fraction
import pytest
from civitas.engine import Simulation
from civitas.tax_policy import assessment,audit
from civitas.persistence import checkpoint_save,checkpoint_load
from civitas.world_genesis import state_fingerprint
from test_public_budget import config


def policy(**kw):
    return dict(step=0,brackets=[dict(lower_cents=0,rate_bps=1000),dict(lower_cents=30,rate_bps=3000)],social_contribution_bps=500,benefit_per_worker_cents=5,benefit_budget_cents=50)|kw


def test_exact_tax_brackets_and_boundaries():
    brackets=policy()['brackets']
    assert [assessment(n,brackets) for n in [-5,0,29,30,31,34,100,1000]]==[0,0,2,3,3,4,24,294]
    for gross in range(1000):
        expected=sum(1000 if n<30 else 3000 for n in range(gross))//10000
        assert assessment(gross,brackets)==expected
    c=config()
    for r in [policy(step=1),policy(brackets=[]),policy(brackets=[dict(lower_cents=1,rate_bps=0)]),policy(social_contribution_bps=8000),policy(benefit_budget_cents=-1)]:
        with pytest.raises(ValueError):replace(c,tax_policy=dict(schema_version=1,schedule=[r])).validate()


@pytest.mark.parametrize('multi',[False,True])
def test_dated_tax_and_benefits_actual_paid_flow(multi,tmp_path):
    r=policy();next_policy=policy(step=3,brackets=[dict(lower_cents=0,rate_bps=0),dict(lower_cents=30,rate_bps=5000)],benefit_budget_cents=100)
    c=replace(config(multi),tax_policy=dict(schema_version=1,schedule=[r,next_policy]));s=Simulation(c)
    for i in range(7):
        p=s.step();m=p.metrics
        assert all(r['effective_step']==(0 if i<3 else 3) for r in m['fiscal_tax_decisions'])
        assert m['fiscal_income_tax_assessed_cents']==sum(r['tax_due'] for r in m['fiscal_tax_decisions'])
        assert m['fiscal_social_contributions_cents']==sum(r['contribution_paid'] for r in m['fiscal_tax_decisions'])
        assert m['fiscal_unemployment_benefits_cents']==(50 if i<3 else 100)
        assert sum(r['unemployed_workers'] for r in m['fiscal_benefit_decisions'])==m['total_unemployed']
        assert m['fiscal_unemployment_benefits_unpaid_cents']>0
        assert m['disposable_income_total_cents']==m['household_gross_wages_cents']-m['household_income_tax_cents']-m['fiscal_social_contributions_cents']+m['household_transfer_income_cents']+m['household_dividend_income_cents']
        assert m['public_cash_statement']['cash_discrepancy']==0
        if i==2:
            path=tmp_path/'tax.npz';checkpoint_save(path,c,s.state,s.rng.bit_generator.state);cfg,state,rng=checkpoint_load(path);other=Simulation(cfg,state=state,rng_state=rng)
        elif i>2:
            q=other.step();assert p.metrics==q.metrics and p.monetary_transactions==q.monetary_transactions
            assert state_fingerprint(s.state)==state_fingerprint(other.state)
        bad=deepcopy(p);bad.metrics['fiscal_tax_decisions'][0]['tax_due']+=1
        with pytest.raises(AssertionError):audit(c,bad,s.state)


def test_zero_income_no_unfunded_benefit_or_jobs():
    c=replace(config(),tax_policy=dict(schema_version=1,schedule=[policy(benefit_budget_cents=100000)]),
              sectors=tuple(replace(x,demand_probability=0) for x in config().sectors))
    s=Simulation(c)
    for _ in range(4):
        p=s.step();m=p.metrics
        assert m['household_gross_wages_cents']==m['government_tax_revenue_cents']==m['fiscal_social_contributions_cents']==m['fiscal_unemployment_benefits_cents']==0
        assert m['total_employed']==0 and m['fiscal_unemployment_benefits_unpaid_cents']==m['labor_force']*5
        assert s.state.gov_cash==0
