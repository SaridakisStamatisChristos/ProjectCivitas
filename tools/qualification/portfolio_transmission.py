"""M5 matched portfolio and investment observations; synthetic, no sign gate."""
import argparse
from dataclasses import replace
from pathlib import Path
from civitas.engine import Simulation
from civitas.experiments import atomic_json
from civitas.persistence import config_digest
from tools.qualification.nominal_transmission import cases as nominal_cases

STEPS=7
SEEDS=(7,13,29)
PORTFOLIO=dict(income_saving_bps=0,wealth_target_bps=0,term_periods=0,early_release_bps=10000,demand_rate_bps=0,savings_rate_bps=0)
INVEST=dict(min_sales_bps=3000,max_credit_rate_bps=3000,require_operating_surplus=True)


def cases(seed):
    c=next(c for name,c in nominal_cases(seed) if name=='control')
    c=replace(c,steps=STEPS,household_savings_rate=0,savings_essential_sector='final',portfolio_policy=PORTFOLIO,investment_policy=INVEST,
              equity_market_policy=dict(initial_quote_cents=100,max_quote_cents=5000,orders=[]))
    yield 'control',c
    saving={**PORTFOLIO,'income_saving_bps':7000,'wealth_target_bps':5000}
    yield 'precautionary',replace(c,portfolio_policy=saving)
    yield 'term-remuneration',replace(c,portfolio_policy={**saving,'term_periods':3,'early_release_bps':2000,'demand_rate_bps':100,'savings_rate_bps':300})
    yield 'tight-credit',replace(c,portfolio_policy=saving,investment_policy={**INVEST,'max_credit_rate_bps':0})
    yield 'liquidity-drain',replace(c,portfolio_policy=saving,open_market_policy=dict(max_face_minor=40000,min_price_bps=8000,max_price_bps=12000,requests=[dict(step=2,kind='omo_issue',bank_index=0,face=40000,maturity=STEPS+1)]))
    state=Simulation(c).state;owners=set(map(int,state.firm_owner_households[0]));old=min(owners);a,b=[i for i in range(len(state.household_cash)) if i not in owners][:2]
    yield 'equity-funding',replace(c,equity_market_policy={**c.equity_market_policy,'orders':[dict(step=2,kind='mark',firm_id=0,price_cents=200),dict(step=2,kind='primary',firm_id=0,buyer=a,price_cents=200),dict(step=3,kind='secondary',firm_id=0,buyer=b,seller=old,price_cents=200)]})


def run(c):
    s=Simulation(c);rows=[]
    for i in range(STEPS):
        p=s.step();m=p.metrics
        assert m['money_discrepancy_cents']==0 and all(v==0 for v in m['environment_discrepancies'].values())
        consumption=m['macro_nominal_consumption_cents'];income=m['disposable_income_total_cents']
        rows.append(dict(step=i,disposable_income=income,consumption=consumption,household_saving_flow=income-consumption,
            saving_contributions=m['household_savings_deposited_cents'],saving_redemptions=m['household_savings_withdrawn_cents'],
            deposit_income=m['bank_demand_interest_cents']+m['bank_savings_interest_cents'],savings_stock=sum(map(int,s.state.household_savings)),demand_stock=sum(map(int,s.state.household_cash)),
            pending=m.get('bank_pending_payment_cents',0),settlement_blocked=m.get('settlement_blocked_consumer_purchases',0),
            capital_added=m['capital_added_units'],capital_depreciated=m['capital_depreciated_units'],capital_stock=m['capital_stock_units'],credit=m['bank_loan_origination_cents'],principal=m['firm_loan_liabilities_cents'],interest_paid=m['interest_paid_cents'],
            primary_equity=m['equity_primary_subscription_cents'],secondary_equity=m['equity_secondary_trade_cents'],quoted_equity=m['equity_market']['quoted_equity_total'],realized_equity_gain=sum(m['equity_market']['cumulative_realized_gain_by_household']),unrealized_equity_gain=sum(m['equity_market']['unrealized_gain_by_household']),
            equity_holders=[len(o) for o in s.state.firm_owner_households],base=m['base_money_cents'],broad=m['broad_money_cents'],output=m['macro_reference_net_output_cents'],turnover=m['macro_gross_cash_transfer_cents']))
    return dict(config_sha256=config_digest(c),scenario=c.to_dict(),trajectory=rows)


def qualify(seeds):
    records={}
    for seed in seeds:
        group={name:run(c) for name,c in cases(seed)}
        assert group['equity-funding']['trajectory'][:2]==group['control']['trajectory'][:2]
        assert sum(r['credit'] for r in group['tight-credit']['trajectory'])==0
        assert sum(r['primary_equity'] for r in group['equity-funding']['trajectory'])==200
        assert sum(r['secondary_equity'] for r in group['equity-funding']['trajectory'])==200
        records[str(seed)]=group
    return dict(status='PASS',periods=STEPS,seeds=list(seeds),records=records,limitations='Household saving flow is disposable income less consumption, not the change in deposits or national net saving. Term product is pooled. Equity uses posted dated prices, not an auction. Synthetic scenarios, no sign gate.')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True);p.add_argument('--seeds',type=int,nargs='+',default=list(SEEDS));a=p.parse_args();atomic_json(a.output,qualify(a.seeds))
