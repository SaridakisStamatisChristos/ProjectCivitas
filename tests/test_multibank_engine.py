from dataclasses import replace
from pathlib import Path
import numpy as np
import pytest
from civitas.engine import Simulation
from civitas.model import Scenario
from civitas.persistence import checkpoint_save,checkpoint_load
from civitas.world_genesis import state_fingerprint
from civitas import sdk

ROOT=Path(__file__).resolve().parents[1]
def config():return Scenario.from_file(ROOT/"scenarios/integrated_two_bank_economy_v1.json")

def test_actual_two_bank_production_credit_and_restart(tmp_path):
    c=replace(config(),loan_loss_provision_bps=2500)
    s=Simulation(c)
    base=s.state.initial_total_money
    opening=s.state.deposit_bridge.bank_books()
    assert opening["bank:0"]["reserves"]==opening["bank:1"]["reserves"]==135000
    assert opening["bank:0"]["equity"]==opening["bank:1"]["equity"]==5000
    assert opening["bank:0"]["owners"]==[0,2,4,6,8]
    credit=0;cross=0
    for _ in range(12):
        p=s.step();m=p.metrics
        books=m["commercial_bank_books"]
        assert sum(b["reserves"] for b in books.values())==base
        assert sum(b["deposits"] for b in books.values())==m["bank_deposit_liabilities_cents"]
        assert sum(b["equity"] for b in books.values())==m["bank_book_equity_cents"]
        assert m["money_discrepancy_cents"]==m["loan_discrepancy_cents"]==m["goods_discrepancy_units"]==0
        credit+=m["bank_loan_origination_cents"]
        cross+=sum(any(x["account"].startswith("i|reserve:") for x in e["postings"]) for e in p.monetary_transactions)
    assert cross>0 and credit>0
    path=tmp_path/"multi.npz";checkpoint_save(path,c,s.state,s.rng.bit_generator.state)
    cfg,st,rng=checkpoint_load(path);other=Simulation(cfg,state=st,rng_state=rng)
    for _ in range(12):
        p,q=s.step(),other.step()
        assert p.metrics==q.metrics and p.monetary_transactions==q.monetary_transactions
    assert state_fingerprint(s.state)==state_fingerprint(other.state)
    assert s.state.environment.stocks["ore"]==0

def test_actual_cross_bank_transfer_and_rejection():
    s=Simulation(config());st=s.state;b=st.deposit_bridge
    before=b.network.reserve_balances()
    st.transfer("firm",0,"household",1,100,"wages")
    assert b.network.reserve_balances()=={"bank:0":before["bank:0"]-100,"bank:1":before["bank:1"]+100}
    state=b.to_dict();cash=st.firm_cash.copy()
    with pytest.raises(ValueError):st.transfer("firm",0,"household",1,int(cash[0])+1,"wages")
    assert b.to_dict()==state and np.array_equal(cash,st.firm_cash)

def test_sdk_multibank_and_config_validation(tmp_path):
    c=config()
    for changes in ({"deposit_bank_count":True},{"deposit_bank_count":0},{"deposit_bank_count":11},
                    {"monetary_regime":"fixed_base"}):
        with pytest.raises(ValueError):replace(c,**changes).validate()
    out=tmp_path/"run";sdk.run(c,out,steps=4)
    assert sdk.audit_run(out)["exact_replay"]


def test_actual_cross_bank_savings_orders_and_replay(tmp_path):
    c=replace(config(),deposit_cross_bank_savings=True)
    s=Simulation(c)
    submissions=settlements=0
    for _ in range(4):
        p=s.step()
        submissions+=p.metrics["bank_queued_payment_submissions"]
        settlements+=p.metrics["bank_queued_payment_settlements"]
        assert p.metrics["bank_pending_payment_count"]==0
        assert p.metrics["household_savings_deposited_cents"]==sum(t["cents"] for t in p.transactions if t["reason"]=="savings_deposit")
        assert p.metrics["base_money_cents"]==s.state.initial_total_money
    assert submissions==settlements>0
    path=tmp_path/"queue.npz";checkpoint_save(path,c,s.state,s.rng.bit_generator.state)
    cfg,st,rng=checkpoint_load(path);other=Simulation(cfg,state=st,rng_state=rng)
    for _ in range(3):
        a,b=s.step(),other.step()
        assert a.metrics==b.metrics and a.bank_transactions==b.bank_transactions and a.monetary_transactions==b.monetary_transactions


def test_engine_queue_reserve_shortage_and_retry(tmp_path):
    from civitas.finance import originate,CreditFlows
    from civitas.banking import BankConfig
    c=replace(config(),deposit_cross_bank_savings=True,banking={**config().banking,"capital_bps":0,"reserve_bps":0})
    sim=Simulation(c);s=sim.state;b=s.deposit_bridge
    initial=b.network.reserve_balances()["bank:0"]
    originate(s,0,initial,np.zeros_like(s.household_savings),CreditFlows.empty(s),
              rate_bps=0,term_periods=4,bank_config=BankConfig.from_dict(c.banking))
    s.transfer("firm",0,"household",1,initial,"wages")
    assert b.network.reserve_balances()["bank:0"]==0
    before=b.ledger.to_dict();cash=int(s.household_cash[0])
    assert b.queue_savings(s,{0:20},0)==0
    assert b.ledger.to_dict()==before and int(s.household_cash[0])==cash
    assert b.pending_orders()[0]["amount"]==20
    assert s.bank_events[-1]["reason"]=="insufficient_reserves"
    path=tmp_path/"pending.npz";checkpoint_save(path,c,s,sim.rng.bit_generator.state)
    cfg,st,rng=checkpoint_load(path);other=Simulation(cfg,state=st,rng_state=rng)
    for x in (s,other.state):
        x.transfer("household",1,"firm",0,30,"sale")
        assert x.deposit_bridge.queue_savings(x,{},0)==20
        assert x.deposit_bridge.pending_orders()==()
        assert x.deposit_bridge.queue_savings(x,{},0)==0
        assert int(x.household_cash[0])==cash-20
        assert int(x.household_savings[0])==20
    assert s.deposit_bridge.to_dict()==other.state.deposit_bridge.to_dict()


def test_cross_savings_policy_rejects_unsupported_emergency_withdrawal():
    c=config()
    with pytest.raises(ValueError):replace(c,deposit_cross_bank_savings=True,savings_emergency_food_enabled=True).validate()
    with pytest.raises(ValueError):replace(c,deposit_bank_count=1,deposit_cross_bank_savings=True).validate()
