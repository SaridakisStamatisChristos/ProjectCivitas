from dataclasses import replace
from pathlib import Path
import numpy as np
import pytest
from civitas.engine import Simulation
from civitas.model import Scenario
from civitas.finance import CreditFlows,originate
from civitas.banking import BankConfig
from civitas.persistence import checkpoint_save,checkpoint_load

ROOT=Path(__file__).resolve().parents[1]
def config(budget=50):
    c=Scenario.from_file(ROOT/"scenarios/integrated_two_bank_economy_v1.json")
    return replace(c,banking={**c.banking,"initial_capital_cents":2,"owner_count":2,"capital_bps":0,"reserve_bps":0},
        deposit_resolution={"protected_cap_minor":1000000,"protection_budget_minor":budget},
        labor_participation=0,capital_investment_budget_share=0,credit_interest_bps=0,
        credit_repayment_fraction=0,firm_salvage_enabled=False,household_savings_rate=0)

def stressed(budget):
    sim=Simulation(config(budget));sim.step()
    st=sim.state;c=sim.scenario
    # Deliberate adverse opening fixture, no unbalanced injection.
    st.transfer("household",0,"government",0,100,"wage_tax")
    originate(st,1,20000,np.zeros_like(st.household_savings),CreditFlows.empty(st),
              rate_bps=0,term_periods=4,bank_config=BankConfig.from_dict(c.banking))
    for f in (1,3,5):
        st.transfer("firm",f,"household",1,int(st.firm_cash[f]),"wages")
    return sim

@pytest.mark.parametrize("budget",[0,50,1000])
def test_actual_bank_default_and_funded_resolution(tmp_path,budget):
    sim=stressed(budget);st=sim.state;base=st.initial_total_money
    p=sim.step();m=p.metrics
    assert m["loan_defaults_cents"]==20000
    assert m["bank_resolutions_count"]==1
    assert m["bank_deposit_haircuts_cents"]==19999
    assert m["bank_protected_loss_cents"]==19999
    assert m["bank_protection_paid_cents"]==min(budget,100)
    assert m["commercial_bank_books"]["bank:1"]["equity"]==0
    assert m["base_money_cents"]==base
    assert m["loan_discrepancy_cents"]==m["money_discrepancy_cents"]==m["firm_cashflow_discrepancy_cents"]==0
    assert m["macro_gross_cash_transfer_cents"]==sum(t["cents"] for t in p.transactions)+min(budget,100)
    assert sim.state.gov_cash==100-min(budget,100)
    path=tmp_path/"resolved.npz";checkpoint_save(path,sim.scenario,sim.state,sim.rng.bit_generator.state)
    cfg,st,rng=checkpoint_load(path);other=Simulation(cfg,state=st,rng_state=rng)
    a,b=sim.step(),other.step()
    assert a.metrics==b.metrics and a.monetary_transactions==b.monetary_transactions

def test_resolution_policy_validation():
    c=config()
    for changes in ({"deposit_bank_count":1},{"deposit_resolution":{}},
                    {"deposit_resolution":{"protected_cap_minor":True,"protection_budget_minor":1}}):
        with pytest.raises(ValueError):replace(c,**changes).validate()
