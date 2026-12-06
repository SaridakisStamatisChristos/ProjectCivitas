from dataclasses import replace
from copy import deepcopy
import pytest
import numpy as np
from civitas.engine import Simulation
from civitas.finance import CreditFlows,originate
from civitas.banking import BankConfig
from civitas.persistence import checkpoint_save,checkpoint_load
from civitas.balance_sheet import capture_book_snapshot
from civitas.firm_claims_audit import audit_claims_period,capture_contracts
from test_interest_credit import world

def bank_world(**opts):
    bank=dict(initial_capital_cents=200,owner_count=2,deposit_share_bps=5000,
        withdrawal_share_bps=0,reserve_bps=2500,capital_bps=2000)
    bank.update(opts)
    return world(banking=bank)

def advance(s,cents=300):
    st=s.state
    originate(st,0,cents,np.zeros(len(st.household_cash),dtype=np.int64),CreditFlows.empty(st),
        rate_bps=s.scenario.credit_interest_bps,term_periods=s.scenario.credit_term_periods,
        bank_config=BankConfig.from_dict(s.scenario.banking))

def test_funded_bank_and_checkpoint(tmp_path):
    s=bank_world(deposit_share_bps=1000)
    p=s.step();base=p.metrics["base_money_cents"]
    assert s.state.bank.reserves==1380
    assert p.metrics["bank_book_equity_cents"]==200
    assert p.metrics["bank_deposit_liabilities_cents"]==1180
    before=s.state.total_money()-s.state.gov_cash-s.state.bank.reserves+sum(s.state.bank.deposits)
    advance(s)
    assert s.state.total_money()==base
    assert s.state.total_money()-s.state.gov_cash-s.state.bank.reserves+sum(s.state.bank.deposits)==before+300
    p=s.step()
    path=tmp_path/"bank.npz";checkpoint_save(path,s.scenario,s.state,s.rng.bit_generator.state)
    cfg,state,rng=checkpoint_load(path);other=Simulation(cfg,state=state,rng_state=rng)
    assert s.step().metrics==other.step().metrics
    assert capture_book_snapshot(s.state,s.scenario).totals()==capture_book_snapshot(other.state,other.scenario).totals()

def test_bank_withdrawal_queue_and_insolvency():
    s=bank_world(reserve_bps=0,capital_bps=0,withdrawal_shock_step=1)
    s.step();advance(s,3000)
    # Severe funded borrower loss, without creating or destroying base money.
    s.state.transfer("firm",0,"household",1,int(s.state.firm_cash[0]),"opening_stress")
    p=s.step()
    assert p.metrics["bank_withdrawal_requests_cents"]==5900
    assert p.metrics["bank_withdrawals_cents"]==3100
    assert p.metrics["bank_deposit_haircuts_cents"]==2800
    assert p.metrics["bank_pending_withdrawals_cents"]==0
    assert p.metrics["loan_defaults_cents"]==3000
    assert p.metrics["bank_deposit_haircuts_cents"]>0
    assert p.metrics["bank_book_equity_cents"]==0
    assert p.metrics["loan_discrepancy_cents"]==0
    assert p.metrics["interest_discrepancy_cents"]==0

def test_bank_lending_limit_atomic():
    s=bank_world();s.step();b=s.state.bank.to_dict()
    with pytest.raises(ValueError):advance(s,100000)
    assert s.state.bank.to_dict()==b and not s.state.loans

def test_wind_down_returns_residual():
    s=bank_world(wind_down_step=1)
    s.step();p=s.step()
    assert p.metrics["bank_closed"]==1
    assert p.metrics["bank_distributions_cents"]==200
    assert p.metrics["bank_reserves_cents"]==p.metrics["bank_deposit_liabilities_cents"]==0
    assert s.state.total_money()==s.state.initial_total_money

def test_solvent_bank_illiquidity_preserves_unpaid_request():
    s=bank_world(reserve_bps=0,capital_bps=0,withdrawal_shock_step=1)
    s.step();advance(s,3000)
    p=s.step()
    assert p.metrics["bank_withdrawal_requests_cents"]==5900
    assert p.metrics["bank_withdrawals_cents"]==3100
    assert p.metrics["bank_pending_withdrawals_cents"]==2800
    assert p.metrics["bank_deposit_liabilities_cents"]==2800
    assert p.metrics["bank_deposit_haircuts_cents"]==0
    assert p.metrics["bank_book_equity_cents"]==200
    assert p.metrics["bank_reserves_cents"]==0
