from dataclasses import replace
from fractions import Fraction
import pytest
from civitas.engine import Simulation
from civitas.model import Scenario
from civitas.persistence import checkpoint_save,checkpoint_load
from civitas.portfolio import contribution,redemption_limits
from civitas.investment_policy import need

POLICY=dict(income_saving_bps=5000,wealth_target_bps=3000,term_periods=2,early_release_bps=2500,demand_rate_bps=100,savings_rate_bps=200)
INVEST=dict(min_sales_bps=3000,max_credit_rate_bps=1000,require_operating_surplus=True)

def config():
    c=Scenario.from_file('scenarios/integrated_two_bank_cross_credit_v1.json')
    return replace(c,household_savings_rate=0,savings_essential_sector='final',portfolio_policy=POLICY,investment_policy=INVEST)


def test_wealth_target_and_funding_bounds():
    assert contribution(1000,0,500,100,POLICY)==250
    assert contribution(1000,500,500,100,POLICY)==0
    assert contribution(120,0,500,100,POLICY)==20
    assert contribution(1000,0,-500,100,POLICY)==0
    assert need(INVEST,4,10,1,100,20,500)==1
    assert need(INVEST,4,10,1,100,60,-1)==1
    assert need(INVEST,4,10,1,100,60,1)==6


def test_term_contract_and_opening_interest():
    c=config();s=Simulation(c);b=s.state.deposit_bridge
    s.state.transfer('household',0,'savings',0,400,'savings_deposit')
    assert redemption_limits(s.state,POLICY)[0]==100
    p=s.step();assert p.metrics['bank_savings_interest_cents']>=8
    for _ in range(2):s.step()
    # Full maturity can be checked under a product with no new top-ups.
    c=replace(c,portfolio_policy={**POLICY,'income_saving_bps':0,'demand_rate_bps':0,'savings_rate_bps':0})
    s=Simulation(c);s.state.transfer('household',0,'savings',0,400,'savings_deposit')
    assert redemption_limits(s.state,c.portfolio_policy)[0]==100
    s.step();s.step();assert redemption_limits(s.state,c.portfolio_policy)[0]==400


def test_real_deposit_interest_and_replay(tmp_path):
    c=config();s=Simulation(c);base=s.state.total_money();capital=0
    for _ in range(3):
        opening_cash=list(s.state.household_cash);opening_savings=list(s.state.household_savings)
        p=s.step();assert p.metrics['bank_demand_interest_cents']==sum(int(Fraction(int(x),100)) for x in opening_cash)
        assert p.metrics['bank_savings_interest_cents']==sum(int(Fraction(int(x),50)) for x in opening_savings)
        assert s.state.total_money()==base and p.metrics['money_discrepancy_cents']==0
        capital+=p.metrics['capital_added_units']
    assert capital>0
    path=tmp_path/'portfolio.npz';checkpoint_save(path,c,s.state,s.rng.bit_generator.state)
    cfg,state,rng=checkpoint_load(path);other=Simulation(cfg,state=state,rng_state=rng)
    p,q=s.step(),other.step();assert p.metrics==q.metrics and p.monetary_transactions==q.monetary_transactions
    assert s.state.deposit_bridge.ledger.to_dict()==other.state.deposit_bridge.ledger.to_dict()


def test_rate_cap_and_legacy_serialization():
    c=config();high=Simulation(replace(c,investment_policy={**INVEST,'max_credit_rate_bps':0}))
    for _ in range(4):
        p=high.step();assert p.metrics['bank_loan_origination_cents']==0
    for bad in [replace(c,portfolio_policy={**POLICY,'term_periods':True}),replace(c,household_savings_rate=.1),replace(c,investment_policy={**INVEST,'min_sales_bps':10001})]:
        with pytest.raises(ValueError):bad.validate()
    assert 'portfolio_policy' not in replace(c,portfolio_policy=None).to_dict()
    assert 'investment_policy' not in replace(c,investment_policy=None).to_dict()


def test_unfunded_crisis_can_clear_without_rescue():
    from tools.qualification.monetary_transmission import cases
    c=next(c for name,c in cases(7) if name=='liquidity-crisis')
    s=Simulation(replace(c,deposit_funding=None));blocked=0
    for _ in range(6):
        p=s.step();assert p.metrics['money_discrepancy_cents']==0
        assert all(v==0 for v in p.metrics['environment_discrepancies'].values())
        blocked+=p.metrics.get('settlement_blocked_consumer_purchases',0)
        assert p.metrics.get('bank_interbank_funding_cents',0)==0
    assert blocked>0 and p.metrics['bank_pending_payment_cents']>0


def test_actual_matured_emergency_redemption_single_bank():
    c=replace(config(),deposit_bank_count=1,deposit_cross_bank_savings=False,deposit_cross_bank_credit=False,
              portfolio_policy={**POLICY,'income_saving_bps':0,'term_periods':0,'demand_rate_bps':0,'savings_rate_bps':0})
    s=Simulation(c)
    for h in range(len(s.state.household_cash)):
        n=int(s.state.household_cash[h]);s.state.transfer('household',h,'savings',h,n,'savings_deposit')
    s.step();s.step();p=s.step()
    assert p.metrics['household_savings_withdrawn_cents']>0 and p.metrics['money_discrepancy_cents']==0
    assert any(t['reason']=='savings_withdrawal' for t in p.transactions)


def test_depreciation_saving_and_actual_physical_acquisition():
    c=replace(config(),capital_depreciation_rate=.2,capital_investment_budget_share=.1)
    s=Simulation(c);added=depreciated=0
    for _ in range(4):
        opening=int(sum(s.state.firm_capital));p=s.step();m=p.metrics
        assert m['macro_reference_gross_saving_cents']==m['macro_reference_net_output_cents']-m['macro_reference_consumption_cents']
        assert m['macro_reference_net_saving_cents']==m['macro_reference_gross_saving_cents']-m['macro_reference_capital_consumption_cents']
        assert m['macro_reference_capital_consumption_cents']==80*m['capital_depreciated_units']
        assert m['capital_stock_units']==opening+m['capital_added_units']-m['capital_depreciated_units']-m.get('firm_liquidation_capital_units',0)
        added+=m['capital_added_units'];depreciated+=m['capital_depreciated_units']
    assert added and depreciated


def test_term_interest_and_actual_redemption_during_unfunded_run():
    from tools.qualification.monetary_transmission import cases
    c=next(c for name,c in cases(7) if name=='liquidity-crisis')
    c=replace(c,deposit_funding=None,household_savings_rate=0,savings_essential_sector='final',portfolio_policy={**POLICY,'term_periods':3,'early_release_bps':2500,'income_saving_bps':10000,'wealth_target_bps':6000})
    s=Simulation(c);withdrawn=interest=0
    for _ in range(6):
        p=s.step();m=p.metrics
        assert m['money_discrepancy_cents']==0 and m.get('bank_interbank_funding_cents',0)==0
        withdrawn+=m['household_savings_withdrawn_cents'];interest+=m['bank_savings_interest_cents']
    assert m['bank_pending_payment_cents']>0 and withdrawn>0 and interest>0
