from dataclasses import replace
from pathlib import Path
import numpy as np
import pytest
from civitas.deposit_settlement import CreditPolicy, SingleBankSettlement
from civitas.engine import Simulation
from civitas.model import Scenario
from civitas.persistence import checkpoint_save, checkpoint_load
from civitas.banking import BankConfig
from civitas.finance import originate,CreditFlows

ROOT=Path(__file__).resolve().parents[1]
def config(count=2):
    c=Scenario.from_file(ROOT/"scenarios/integrated_two_bank_economy_v1.json")
    return replace(c,deposit_bank_count=count,deposit_prudential={
        "sector_risk_weights_bps":[20000,10000,5000],
        "concentration_equity_bps":5000,"reserve_buffer_minor":1000})

def test_exact_weighted_capital_concentration_and_buffer():
    c=config();s=Simulation(c).state;b=s.deposit_bridge
    # Each bank has equity 5000 and base reserves 135000. A 200% weight
    # at a 20% capital ratio permits 12500, but 50% equity exposure caps at 2500.
    assert b.headroom(s,0)==2500
    assert b.headroom(s,1)==2500
    cfg=BankConfig.from_dict(c.banking)
    flow=CreditFlows.empty(s);caps=np.zeros_like(s.household_savings)
    originate(s,0,2000,caps,flow,rate_bps=0,term_periods=4,bank_config=cfg)
    assert b.headroom(s,0)==500
    assert b.headroom(s,1)==2500
    assert b.risk_observations(s,0)["bank:0"]["weighted_exposure_10000th_minor"]==40000000
    assert b.risk_observations(s,0)["bank:0"]["capital_required_minor"]==800
    before=b.to_dict()
    with pytest.raises(ValueError):originate(s,0,501,caps,flow,rate_bps=0,term_periods=4,bank_config=cfg)
    assert b.to_dict()==before

def test_weighted_capital_exact_floor_and_liquidity():
    entities={"cb":"central_bank","b":"bank","h":"household","f:0":"firm","f:1":"firm"}
    p=CreditPolicy(2000,0,10000,(20000,5000),None,100)
    s=SingleBankSettlement.opening_book(entities=entities,bank="b",issuer="cb",currency="CIV",
        precision=2,deposits=[("h","h",1000),("f0","f:0",0),("f1","f:1",0)],policy=p)
    s.subscribe_capital("h",100,step=0,reference="capital")
    assert s.credit_headroom("f:0")==250
    assert s.credit_headroom("f:1")==1000
    s.originate("loan","f0",249,rate_bps=0,maturity_step=3,step=1,reference="loan")
    assert s.credit_headroom("f:0")==1 and s.credit_headroom("f:1")==4
    s.provision("loan",1,step=1,reference="loss")
    assert s.credit_headroom("f:0")==s.credit_headroom("f:1")==0
    p=CreditPolicy(0,5000,10000,(),None,600)
    t=SingleBankSettlement(s.ledger,"b","CIV",p)
    assert t.credit_headroom("f:0")==0

@pytest.mark.parametrize("count",[1,2])
def test_actual_risk_policy_replay_and_delinquency(tmp_path,count):
    c=replace(config(count),credit_repayment_fraction=0,loan_loss_provision_bps=2500)
    s=Simulation(c);observed=0
    for _ in range(4):
        period=s.step()
        risk=period.metrics["bank_prudential_books"]
        assert sum(r["delinquent_principal_minor"] for r in risk.values())==period.metrics["delinquent_principal_cents"]
        observed+=sum(r["weighted_exposure_10000th_minor"] for r in risk.values())
    assert observed>0
    path=tmp_path/"risk.npz";checkpoint_save(path,c,s.state,s.rng.bit_generator.state)
    cfg,st,rng=checkpoint_load(path);other=Simulation(cfg,state=st,rng_state=rng)
    for _ in range(4):
        a,b=s.step(),other.step()
        assert a.metrics==b.metrics and a.monetary_transactions==b.monetary_transactions

@pytest.mark.parametrize("raw",[
    {},{"sector_risk_weights_bps":[10000],"concentration_equity_bps":None,"reserve_buffer_minor":0},
    {"sector_risk_weights_bps":[True,10000,10000],"concentration_equity_bps":None,"reserve_buffer_minor":0},
    {"sector_risk_weights_bps":[10000]*3,"concentration_equity_bps":-1,"reserve_buffer_minor":0},
    {"sector_risk_weights_bps":[10000]*3,"concentration_equity_bps":None,"reserve_buffer_minor":-1}])
def test_invalid_policy_rejected(raw):
    with pytest.raises(ValueError):replace(config(),deposit_prudential=raw).validate()
