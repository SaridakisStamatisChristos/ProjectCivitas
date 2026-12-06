from dataclasses import replace
import numpy as np
import pytest
from civitas.claims import classify_firm, settlement_plan
from civitas.state import LoanContract
from civitas.engine import Simulation
from civitas.finance import CreditFlows, originate, service_loans
from civitas.firm_lifecycle import LifecycleFlows, liquidate
from test_firm_lifecycle import scenario, bankrupt

RULE="seniority_pro_rata_v1"
def claims(values):
    return [LoanContract(h,0,cents,age) for h,cents,age in values]

@pytest.mark.parametrize("cash,expected",[(0,[0,0,0]),(9,[3,6,0]),(12,[4,8,0]),(14,[4,8,2]),(30,[4,8,10])])
def test_seniority_and_pro_rata(cash,expected):
    assert settlement_plan(claims([(1,4,0),(2,8,0),(0,10,1)]),cash,rule=RULE)==expected

def test_equal_remainders_use_lender_id_then_contract_order():
    assert settlement_plan(claims([(2,1,0),(0,1,0),(1,1,0)]),2,rule=RULE)==[0,1,1]

def test_distress_distinguishes_assets_from_liquidity():
    sim=Simulation(scenario(firm_identity_mode="legal_entity_v1",creditor_priority_rule=RULE))
    s=sim.state
    # 100 principal, 100 original cash, 200 productive book assets.
    s.transfer("household",0,"savings",0,100,"savings_deposit")
    caps=np.zeros(len(s.household_cash),dtype=np.int64);caps[0]=100
    originate(s,0,100,caps,CreditFlows.empty(s))
    s.transfer("firm",0,"firm",1,200,"capital_purchase")
    s.step=4
    d=classify_firm(s,0,4)
    assert d.book_equity_cents==100 and not d.book_insolvent
    assert d.maturity_liquidity_gap_cents==100
    before=s.total_money()
    cf=CreditFlows.empty(s)
    service_loans(s,repayment_fraction=0,term=4,reserve_cents=1000,flows=cf,priority_rule=RULE)
    assert cf.maturity_default_cents==100
    assert s.total_money()==before
    s.validate()

def test_maturity_reserve_does_not_rank_ahead_of_creditors():
    sim=Simulation(scenario(firm_identity_mode="legal_entity_v1",creditor_priority_rule=RULE))
    s=sim.state
    for h in (0,1):
        s.transfer("household",h,"savings",h,100,"savings_deposit")
        caps=np.zeros(len(s.household_cash),dtype=np.int64);caps[h]=100
        originate(s,0,100,caps,CreditFlows.empty(s))
    s.transfer("firm",0,"firm",1,249,"capital_purchase")
    s.step=4
    cf=CreditFlows.empty(s)
    service_loans(s,repayment_fraction=0,term=4,reserve_cents=1000,flows=cf,priority_rule=RULE)
    assert cf.maturity_due_cents==200 and cf.maturity_default_cents==149
    assert list(s.household_savings[:2])==[26,25]
    assert not s.loans
    s.validate()

def test_priority_liquidation_integrated_accounting():
    sc=scenario(firm_identity_mode="legal_entity_v1",creditor_priority_rule=RULE)
    sim=Simulation(sc)
    bankrupt(sim)
    p=sim.step()
    assert p.metrics["book_insolvency_closures"]==1
    assert p.metrics["contractual_maturity_default_cents"]==0
    assert p.metrics["liquidation_default_cents"]==p.metrics["loan_defaults_cents"]==1200
    assert p.metrics["firm_book_equity_discrepancy_cents"]==0

def test_new_priority_requires_opt_in_registry():
    with pytest.raises(ValueError):
        replace(scenario(),creditor_priority_rule=RULE).validate()
