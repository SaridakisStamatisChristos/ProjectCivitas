from dataclasses import replace
from pathlib import Path
import numpy as np
import pytest
from civitas import sdk
from civitas.engine import Simulation
from civitas.model import Scenario
from civitas.persistence import checkpoint_save, checkpoint_load
from civitas.world_genesis import state_fingerprint
from civitas.monetary_ledger import MonetaryLedger

ROOT=Path(__file__).resolve().parents[1]
def config():return Scenario.from_file(ROOT/"scenarios/integrated_endogenous_deposits_v1.json")

def test_actual_endogenous_economy_and_checkpoint(tmp_path):
    c=config();s=Simulation(c)
    base=s.state.initial_total_money
    prev=s.state.deposit_bridge.money()["broad_minor"]
    originated=0
    for _ in range(12):
        p=s.step();m=p.metrics
        assert m["base_money_cents"]==base==s.state.bank.reserves
        assert m["money_discrepancy_cents"]==m["loan_discrepancy_cents"]==m["interest_discrepancy_cents"]==0
        assert m["macro_base_money_cents"]==base
        assert m["macro_broad_money_cents"]==m["broad_money_cents"]
        assert m["broad_money_cents"]-prev==sum(delta[2] for e in p.monetary_transactions for delta in e["money_delta"])
        prev=m["broad_money_cents"]
        originated+=m["bank_loan_origination_cents"]
    assert originated>0
    path=tmp_path/"new.npz"
    checkpoint_save(path,c,s.state,s.rng.bit_generator.state)
    with np.load(path,allow_pickle=False) as z:assert int(z["checkpoint_version"])==18
    cfg,state,rng=checkpoint_load(path)
    other=Simulation(cfg,state=state,rng_state=rng)
    for _ in range(12):
        a,b=s.step(),other.step()
        assert a.metrics==b.metrics
        assert a.monetary_transactions==b.monetary_transactions
    assert state_fingerprint(s.state)==state_fingerprint(other.state)
    assert MonetaryLedger.from_dict(s.state.deposit_bridge.ledger.to_dict()).to_dict()==s.state.deposit_bridge.ledger.to_dict()
    assert s.state.environment.stocks["ore"]==0

def test_explicit_mode_and_sdk_replay(tmp_path):
    c=config()
    for changes in ({"monetary_regime":"unknown"},{"firm_reentry_enabled":True,"firm_lifecycle_enabled":False},
                    {"integrated_macro_version":None},{"banking":None}):
        with pytest.raises(ValueError):replace(c,**changes).validate()
    out=tmp_path/"run";sdk.run(c,out,steps=4)
    assert (out/"monetary_transactions.jsonl").is_file()
    assert sdk.audit_run(out)["exact_replay"]


def test_actual_period_provision_and_net_book_values(tmp_path):
    c=replace(config(),loan_loss_provision_bps=2500)
    s=Simulation(c)
    for _ in range(2):p=s.step()
    assert p.metrics["bank_loan_origination_cents"]>0
    allowance=p.metrics["bank_loan_loss_allowance_cents"]
    assert allowance>0
    assert allowance==sum(l.outstanding_cents*2500//10000 for l in s.state.loans)
    assert p.metrics["macro_accounts"]["closing"]["loan_valuation_adjustment_cents"]==-allowance
    assert p.metrics["bank_book_equity_cents"]==(
        p.metrics["bank_reserves_cents"]+p.metrics["bank_loan_assets_cents"]+
        p.metrics["bank_interest_assets_cents"]-p.metrics["bank_deposit_liabilities_cents"]-allowance)
    assert any(e["kind"]=="loan_provision" and not e["money_delta"] for e in p.monetary_transactions)
    path=tmp_path/"provision.npz";checkpoint_save(path,c,s.state,s.rng.bit_generator.state)
    cfg,state,rng=checkpoint_load(path);other=Simulation(cfg,state=state,rng_state=rng)
    for _ in range(4):
        a,b=s.step(),other.step()
        assert a.metrics==b.metrics and a.monetary_transactions==b.monetary_transactions
    assert s.state.deposit_bridge.ledger.to_dict()==other.state.deposit_bridge.ledger.to_dict()


def test_monetary_event_trace_tamper_detected():
    from copy import deepcopy
    from civitas.deposit_audit import audit_monetary_period
    from civitas.ledger_audit import capture_opening
    from civitas.balance_sheet import capture_book_snapshot
    s=Simulation(config())
    start=s.state.deposit_bridge.ledger.next_sequence
    opening=capture_opening(s.state);book=capture_book_snapshot(s.state,s.scenario)
    p=s.step()
    bad=deepcopy(p);bad.transactions[0]["cents"]+=1
    with pytest.raises(AssertionError,match="deposit payment postings"):
        audit_monetary_period(opening,book,s.state,bad,start)
    bad=deepcopy(p);bad.monetary_transactions[0]["reference"]="tampered"
    with pytest.raises(AssertionError,match="suffix"):
        audit_monetary_period(opening,book,s.state,bad,start)
