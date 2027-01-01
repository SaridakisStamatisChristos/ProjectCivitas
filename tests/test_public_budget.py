from dataclasses import replace
from copy import deepcopy
from fractions import Fraction
import pytest
from civitas.model import Scenario
from civitas.engine import Simulation
from civitas.persistence import checkpoint_save,checkpoint_load
from civitas.world_genesis import state_fingerprint
from civitas.public_budget import audit,cash_statement
from civitas.ledger_audit import capture_opening


def config(multi=True,**kw):
    c=Scenario.from_file('scenarios/integrated_two_bank_cross_credit_v1.json' if multi else 'scenarios/integrated_endogenous_deposits_v1.json')
    raw=dict(schema_version=1,orders=[dict(step=i,sector=1,units=100,budget_cents=500,purpose='investment') for i in range(1,6)]+[dict(step=0,sector=0,units=100,budget_cents=60,purpose='consumption')],
             payroll=[dict(step=i,max_workers=5,wage_cents=10,budget_cents=40) for i in range(6)])
    return replace(c,capital_investment_budget_share=0,redistribution_share=0,public_budget=raw,**kw)


@pytest.mark.parametrize('multi',[False,True])
def test_funded_public_delivery_and_capital_labor_replay(multi,tmp_path):
    c=config(multi);s=Simulation(c);gov_cap=basis=0;public_pay=0
    for t in range(7):
        opening=capture_opening(s.state);p=s.step();m=p.metrics
        events=[e for e in p.physical_transactions if e['kind']=='public_purchase'];capital=[e for e in events if e['purpose']=='investment'];cons=[e for e in events if e['purpose']=='consumption'];gov_cap+=sum(e['units'] for e in capital);basis+=sum(e['price_cents'] for e in capital)
        public_pay+=m['fiscal_public_wages_cents']
        assert m['government_public_capital_stock_units']==gov_cap and m['government_public_capital_basis_cents']==basis
        assert m['government_final_consumption_units']==sum(e['units'] for e in cons)
        assert m['macro_nominal_consumption_cents']==sum(e['cents'] for e in p.transactions if e['reason']=='sale')
        assert m['macro_reference_government_investment_cents']==80*sum(e['units'] for e in capital)
        assert m['macro_reference_government_consumption_cents']==30*sum(e['units'] for e in cons)
        assert m['macro_reference_net_output_cents']==m['macro_reference_consumption_cents']+m['macro_reference_government_consumption_cents']+m['macro_reference_capital_formation_cents']+m['macro_reference_inventory_change_cents']+m['macro_reference_goods_losses_cents']
        assert m['money_discrepancy_cents']==m['loan_discrepancy_cents']==m['goods_discrepancy_units']==0
        assert not any(m['commodity_discrepancies'].values())
        assert m['public_cash_statement']['cash_discrepancy']==0
        assert m['macro_accounts']['closing']['treasury']['assets_cents']==s.state.gov_cash+basis
        assert all(s.state.last_employment[i]<0 for i in s.state.public_assets['workers'])
        assert m['total_employed']+m['total_unemployed']==m['labor_force']
        if t==0:
            assert m['fiscal_procurement_cents']==60 and m['government_final_consumption_units']==2 and m['fiscal_public_wages_cents']==0
        if t==2:
            assert gov_cap>0 and public_pay>0
            path=tmp_path/'public.npz';checkpoint_save(path,c,s.state,s.rng.bit_generator.state)
            cfg,state,rng=checkpoint_load(path);other=Simulation(cfg,state=state,rng_state=rng)
        elif t>2:
            q=other.step();assert p.metrics==q.metrics and p.monetary_transactions==q.monetary_transactions and state_fingerprint(s.state)==state_fingerprint(other.state)
        bad=deepcopy(p)
        if bad.metrics['public_budget_orders']:
            bad.metrics['public_budget_orders'][0]['paid']+=1
            with pytest.raises(AssertionError):audit(c,bad,opening,s.state)
    assert gov_cap>0 and public_pay>0
    bad=deepcopy(s.state);bad.public_assets['capital_basis_cents']+=1
    with pytest.raises(ValueError):bad.validate_dimensions(c)


def test_unfunded_and_dated_orders_legacy_parity():
    c=config();old=replace(c,public_budget=None);assert 'public_budget' not in old.to_dict()
    future=replace(c,public_budget=dict(schema_version=1,orders=[dict(step=20,sector=0,units=999,budget_cents=9999,purpose='consumption')],payroll=[]))
    a,b=Simulation(old),Simulation(future)
    for _ in range(3):
        x,y=a.step(),b.step();assert x.transactions==y.transactions and x.physical_transactions==y.physical_transactions and x.monetary_transactions==y.monetary_transactions
        assert y.metrics['public_budget_orders']==[] and y.metrics['fiscal_public_wages_cents']==0
    for field,v in [('purpose','magic'),('purpose','investment'),('units',True),('budget_cents',-1)]:
        order=dict(step=0,sector=0,units=1,budget_cents=100,purpose='consumption');order[field]=v
        with pytest.raises(ValueError):replace(c,public_budget=dict(schema_version=1,orders=[order],payroll=[])).validate()


def test_debt_service_not_primary_expenditure():
    c=config();c=replace(c,central_bank_enabled=True,central_bank_rate_bps=0,open_market_policy=dict(max_face_minor=1000,min_price_bps=8000,max_price_bps=12000,requests=[dict(kind='omo_issue',step=0,bank_index=0,face=1000,maturity=2)]),central_bank_operations=[dict(step=1,kind='treasury_sweep_out',cents=700)])
    s=Simulation(c);a=s.step().metrics['public_cash_statement'];assert a['principal_issued']==1000 and a['closing_issuer_cash']==1000 and a['net_financing']==1000
    a=s.step().metrics['public_cash_statement'];assert a['net_sweep_to_issuer']==-700 and a['closing_issuer_cash']==300 and a['net_financing']==0
    a=s.step().metrics['public_cash_statement'];assert a['principal_redeemed']==300 and a['closing_debt']==700 and a['closing_issuer_cash']==0 and a['net_financing']==-300
