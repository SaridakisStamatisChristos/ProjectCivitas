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
