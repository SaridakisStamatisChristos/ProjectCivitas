from dataclasses import replace
from pathlib import Path
import numpy as np
import pytest
from civitas.engine import Simulation
from civitas.model import Scenario
from civitas.finance import originate, CreditFlows
from civitas.banking import BankConfig
from civitas.persistence import checkpoint_save, checkpoint_load

ROOT=Path(__file__).resolve().parents[1]

def config(contagion=False):
    c=Scenario.from_file(ROOT/"scenarios/integrated_two_bank_queued_savings_v1.json")
    return replace(c,deposit_run={"step":0,"bank_index":0,"share_bps":5000},
        deposit_funding={"max_outstanding_minor":30000,"term_periods":10 if contagion else 2,"rate_bps":0 if contagion else 100},
        deposit_prudential={"sector_risk_weights_bps":[10000]*3,"concentration_equity_bps":None,"reserve_buffer_minor":100000 if contagion else 80000},
        deposit_resolution={"protected_cap_minor":1000000,"protection_budget_minor":0} if contagion else None,
        banking={**c.banking,"reserve_bps":0,"capital_bps":0} if contagion else c.banking,
        labor_participation=0,capital_investment_budget_share=0,credit_repayment_fraction=0,
        credit_interest_bps=0,household_savings_rate=0,firm_salvage_enabled=False)

def assert_book(p,base):
    m=p.metrics;rows=m["commercial_bank_books"]
    assert sum(r["reserves"] for r in rows.values())==base==m["base_money_cents"]
    assert sum(r["interbank_assets"] for r in rows.values())==sum(r["interbank_liabilities"] for r in rows.values())==m["bank_interbank_principal_cents"]
    assert sum(r["interbank_interest_assets"] for r in rows.values())==sum(r["interbank_interest_liabilities"] for r in rows.values())==m["bank_interbank_interest_cents"]
    assert m["money_discrepancy_cents"]==m["loan_discrepancy_cents"]==0

def test_actual_funded_bank_lifecycle_and_restart(tmp_path):
    c=config();sim=Simulation(c);base=sim.state.initial_total_money
    a=sim.step();assert_book(a,base)
    assert a.metrics["bank_interbank_funding_cents"]>0
    assert a.metrics["commercial_bank_books"]["bank:1"]["interbank_assets"]>0
    path=tmp_path/"funding.npz";checkpoint_save(path,c,sim.state,sim.rng.bit_generator.state)
    cfg,st,rng=checkpoint_load(path);other=Simulation(cfg,state=st,rng_state=rng)
    accrued=repaid=0
    for _ in range(3):
        a,b=sim.step(),other.step()
        assert a.metrics==b.metrics and a.monetary_transactions==b.monetary_transactions
        assert_book(a,base)
        accrued+=a.metrics["bank_interbank_interest_accrued_cents"]
        repaid+=a.metrics["bank_interbank_repayment_cents"]
    assert accrued>0 and repaid>0

def test_actual_junior_interbank_loss_and_contagion():
    c=config(True);sim=Simulation(c);base=sim.state.initial_total_money
    a=sim.step();assert_book(a,base)
    assert a.metrics["bank_interbank_funding_cents"]>15000
    st=sim.state
    originate(st,0,20000,np.zeros_like(st.household_savings),CreditFlows.empty(st),
              rate_bps=0,term_periods=4,bank_config=BankConfig.from_dict(c.banking))
    st.transfer("firm",0,"household",0,int(st.firm_cash[0]),"wages")
    p=sim.step();assert_book(p,base)
    m=p.metrics
    assert m["loan_defaults_cents"]==20000
    assert m["bank_interbank_writeoffs_cents"]>0
    assert m["bank_deposit_haircuts_cents"]>0
    assert m["bank_resolutions_count"]==2
    assert all(r["equity"]==0 for r in m["commercial_bank_books"].values())
    assert m["bank_protection_paid_cents"]==0

def test_funding_policy_validation():
    c=config()
    for changes in ({"deposit_bank_count":1},{"deposit_funding":{}},
                    {"deposit_funding":{"max_outstanding_minor":1,"term_periods":0,"rate_bps":0}},
                    {"deposit_funding":{"max_outstanding_minor":True,"term_periods":1,"rate_bps":0}}):
        with pytest.raises(ValueError):replace(c,**changes).validate()
