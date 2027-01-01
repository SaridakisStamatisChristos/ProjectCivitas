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
    return replace(c,deposit_run={"step":0,"bank_index":0,"share_bps":100},
        banking={**c.banking,"reserve_bps":0,"capital_bps":0},
        labor_participation=0,capital_investment_budget_share=0,
        credit_repayment_fraction=0,credit_interest_bps=0,
        household_savings_rate=0,firm_salvage_enabled=False)

def test_actual_bank_run_and_reserve_recovery(tmp_path):
    c=config();sim=Simulation(c);st=sim.state;bridge=st.deposit_bridge
    amount=bridge.network.reserve_balances()["bank:0"]
    originate(st,0,amount,np.zeros_like(st.household_savings),CreditFlows.empty(st),
              rate_bps=0,term_periods=4,bank_config=BankConfig.from_dict(c.banking))
    st.transfer("firm",0,"household",1,amount,"wages")
    assert bridge.network.reserve_balances()["bank:0"]==0
    p=sim.step();m=p.metrics
    assert m["bank_run_demand_cents"]>0
    assert m["bank_run_cohort_submitted_cents"]==m["bank_run_demand_cents"]
    assert m["bank_run_cohort_pending_cents"]==m["bank_run_demand_cents"]
    assert m["bank_run_cohort_settled_cents"]==0
    assert m["commercial_bank_books"]["bank:0"]["reserves"]==0
    assert m["modeled_net_worth_gini"] is None
    assert m["negative_modeled_net_worth_households"]>0
    assert m["negative_modeled_net_worth_total_cents"]>0
    assert m["base_money_cents"]==st.initial_total_money
    path=tmp_path/"run.npz";checkpoint_save(path,c,st,sim.rng.bit_generator.state)
    cfg,restored,rng=checkpoint_load(path);other=Simulation(cfg,state=restored,rng_state=rng)
    for x in (sim,other):
        x.state.transfer("household",1,"firm",2,100,"sale")
    a,b=sim.step(),other.step()
    assert a.metrics==b.metrics and a.monetary_transactions==b.monetary_transactions
    assert 0<a.metrics["bank_run_cohort_settled_cents"]<=100
    assert a.metrics["bank_run_cohort_pending_cents"]==m["bank_run_cohort_pending_cents"]-a.metrics["bank_run_cohort_settled_cents"]
    assert a.metrics["bank_run_demand_cents"]==0 and a.metrics["bank_run_cohort_submitted_cents"]==0
    assert a.metrics["base_money_cents"]==st.initial_total_money

def test_invalid_run_contract():
    c=config()
    for changes in ({"deposit_cross_bank_savings":False},
                    {"deposit_run":{"step":0,"bank_index":2,"share_bps":100}},
                    {"deposit_run":{"step":True,"bank_index":0,"share_bps":100}},
                    {"deposit_run":{"step":0,"bank_index":0,"share_bps":0}}):
        with pytest.raises(ValueError):replace(c,**changes).validate()


def test_signed_wealth_observation_preserves_negative_values():
    from civitas.metrics import signed_wealth_observation,gini
    v=np.array([-5,0,15],dtype=object)
    assert signed_wealth_observation(v)=={"gini":None,"negative_count":1,"negative_total_cents":5,
                                         "undefined_reason":"negative modeled net worth"}
    assert list(v)==[-5,0,15]
    with pytest.raises(ValueError):gini(v)
    assert signed_wealth_observation(np.array([1,3],dtype=object))["gini"]==0.25
