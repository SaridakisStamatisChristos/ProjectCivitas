from dataclasses import replace
from fractions import Fraction
import numpy as np
import pytest
from civitas.engine import Simulation
from civitas.model import Scenario
from civitas.persistence import checkpoint_save, checkpoint_load
from research.resource_viability import resource_gate

TREASURY=dict(version=1,reserve_periods_bps=30000,surplus_payout_bps=10000)
CASH=dict(version=2,income_bps=10000,wealth_bps=10000)

def test_ecological_gate_5x_fails_6x_passes():
    assert not resource_gate(final_stock=1298006,capacity=3000000,extraction_total=1935635)
    assert resource_gate(final_stock=2473266,capacity=3600000,extraction_total=1935635)
    assert not resource_gate(final_stock=0,capacity=600000,extraction_total=0)
    assert resource_gate(final_stock=1,capacity=600000,extraction_total=375000)
    assert not resource_gate(final_stock=1,capacity=600000,extraction_total=375001)

@pytest.mark.parametrize("stock,capacity,extraction",[(0,0,0),(2,1,0),(-1,1,0),(1,1,-1),(True,1,0)])
def test_ecological_gate_invalid_domain(stock,capacity,extraction):
    with pytest.raises(ValueError):
        resource_gate(final_stock=stock,capacity=capacity,extraction_total=extraction)

def config(**kw):
    return replace(Scenario(name="e6",population=100,household_size=2,
        initial_household_cash_cents=100000,initial_firm_cash_cents=100000,
        treasury_distribution=TREASURY,budget_demand=CASH,transaction_trace=True,
        household_savings_rate=.1,savings_emergency_food_enabled=False),**kw)

@pytest.mark.parametrize("change",[dict(savings_emergency_food_enabled=True),
    dict(budget_demand=dict(version=1,income_bps=10000,wealth_bps=10000)),
    dict(budget_demand=dict(version=2,income_bps=9000,wealth_bps=1000))])
def test_e6_unsupported_savings_access_rejected(change):
    with pytest.raises(ValueError,match="budget demand savings"):
        config(**change).validate()

def test_savings_ledger_and_checkpoint(tmp_path):
    c=config()
    sim=Simulation(c)
    saved=0
    for _ in range(6):
        opening=sim.state.household_cash.copy()
        p=sim.step()
        deposits=np.zeros_like(opening); income=np.zeros_like(opening); dividends=np.zeros_like(opening)
        predeposit=opening.astype(object)
        for e in p.transactions:
            value=e["cents"]
            if e["source"]=="household" and e["reason"]!="savings_deposit":
                predeposit[e["source_id"]]-=value
            if e["dest"]=="household":
                h=e["dest_id"];predeposit[h]+=value
                if e["reason"] in ("wages","transfer","dividend"):income[h]+=value
                if e["reason"]=="dividend":dividends[h]+=value
            if e["reason"]=="wage_tax":income[e["source_id"]]-=value
            if e["reason"]=="savings_deposit":deposits[e["source_id"]]+=value
            assert e["reason"]!="savings_withdrawal"
        expected=[min(int(y)//10,int(cash)) for y,cash in zip(income,predeposit)]
        assert deposits.tolist()==expected
        np.testing.assert_array_equal(sim.state.prior_dividends_cents,np.maximum(0,dividends-deposits))
        saved+=sum(map(int,deposits))
        assert saved==sum(map(int,sim.state.household_savings))
        assert p.metrics["money_discrepancy_cents"]==0
    assert saved>0
    checkpoint_save(tmp_path/"e6.npz",c,sim.state,sim.rng.bit_generator.state)
    cfg,s,rng=checkpoint_load(tmp_path/"e6.npz")
    other=Simulation(cfg,state=s,rng_state=rng)
    for _ in range(3):
        a,b=sim.step(),other.step()
        assert a.metrics==b.metrics and a.transactions==b.transactions


def test_e6_and_historical_runner_are_distinct(capsys):
    from research import run_e6_savings_sensitivity as e6
    from research import run_savings_sensitivity as historical
    assert e6.RATES == (0,100,500,1000,1500,2000,3000)
    with pytest.raises(SystemExit) as exc:
        historical.main(["--help"])
    assert exc.value.code==0 and "--population" in capsys.readouterr().out
    with pytest.raises(ValueError,match="unknown E6 savings rate"):
        e6.build(42,123)
