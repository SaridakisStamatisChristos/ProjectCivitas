from dataclasses import replace
from pathlib import Path
import numpy as np
import pytest
from civitas.engine import Simulation
from civitas.model import Scenario
from civitas.finance import originate,CreditFlows
from civitas.banking import BankConfig
from civitas.persistence import checkpoint_save,checkpoint_load

ROOT=Path(__file__).resolve().parents[1]
def config():
    c=Scenario.from_file(ROOT/"scenarios/integrated_two_bank_queued_savings_v1.json")
    return replace(c,deposit_cross_bank_credit=True)

def test_actual_cross_bank_origination_and_repayment(tmp_path):
    c=replace(config(),labor_participation=0,capital_investment_budget_share=0,
        credit_repayment_fraction=0,credit_interest_bps=100,
        household_savings_rate=0,firm_salvage_enabled=False)
    sim=Simulation(c);st=sim.state;bridge=st.deposit_bridge
    before=bridge.network.reserve_balances();cash=int(st.firm_cash[0]);base=bridge.money()["base_minor"]
    broad=bridge.money()["broad_minor"]
    originate(st,0,1000,np.zeros_like(st.household_savings),CreditFlows.empty(st),
              rate_bps=100,term_periods=4,bank_config=BankConfig.from_dict(c.banking))
    assert bridge.ledger.position("loan:0")["creditor"]=="bank:1"
    assert bridge.ledger.position("firm:0")["debtor"]=="bank:0"
    assert bridge.network.reserve_balances()=={"bank:0":before["bank:0"]+1000,"bank:1":before["bank:1"]-1000}
    assert int(st.firm_cash[0])==cash+1000 and bridge.money()["broad_minor"]==broad+1000
    sim.step()
    path=tmp_path/"cross.npz";checkpoint_save(path,c,st,sim.rng.bit_generator.state)
    cfg,restored,rng=checkpoint_load(path);other=Simulation(cfg,state=restored,rng_state=rng)
    for _ in range(4):
        a,b=sim.step(),other.step()
        assert a.metrics==b.metrics and a.monetary_transactions==b.monetary_transactions
    assert a.metrics["bank_loan_repayment_cents"]==1000
    assert a.metrics["interest_paid_cents"]==40
    assert a.metrics["base_money_cents"]==base
    assert sim.state.deposit_bridge.ledger.position("loan:0")["status"]=="closed"

def test_remote_capacity_failure_atomic():
    c=config();sim=Simulation(c);s=sim.state;b=s.deposit_bridge
    before=b.to_dict();cash=s.firm_cash.copy();next_id=s.next_loan_id
    with pytest.raises(ValueError):
        originate(s,0,b.headroom(s,0)+1,np.zeros_like(s.household_savings),CreditFlows.empty(s),
                  rate_bps=100,term_periods=4,bank_config=BankConfig.from_dict(c.banking))
    assert b.to_dict()==before and np.array_equal(s.firm_cash,cash) and s.next_loan_id==next_id

@pytest.mark.parametrize("seed",[7,13,29])
def test_multiseed_actual_cross_bank_production(seed):
    c=replace(config(),seed=seed)
    sim=Simulation(c);base=sim.state.initial_total_money
    rows=[p.metrics for p in sim.run(8)]
    assert sum(r["bank_loan_origination_cents"] for r in rows)>0
    assert sum(r["bank_loan_repayment_cents"] for r in rows)>0
    for m in rows:
        assert m["base_money_cents"]==base
        assert m["money_discrepancy_cents"]==m["loan_discrepancy_cents"]==m["goods_discrepancy_units"]==0
        assert sum(b["reserves"] for b in m["commercial_bank_books"].values())==base

def test_invalid_cross_bank_credit():
    with pytest.raises(ValueError):replace(config(),deposit_bank_count=1).validate()
    with pytest.raises(ValueError):replace(config(),deposit_cross_bank_credit=1).validate()
