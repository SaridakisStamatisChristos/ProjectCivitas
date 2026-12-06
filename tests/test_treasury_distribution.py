"""Treasury policy boundaries, independent transaction reconstruction and restart."""
from dataclasses import replace
import numpy as np
import pytest

from civitas.dividend_policy import treasury_dividend
from civitas.engine import Simulation
from civitas.model import Scenario
from civitas import sdk

POLICY = dict(version=1, reserve_periods_bps=10000, surplus_payout_bps=10000)


@pytest.mark.parametrize("cash,capital,cost,reserve,payout,expected", [
    (500, 100, 80, 30000, 10000, 260),
    (500, 100, 80, 30000, 5000, 130),
    (90, 100, 0, 0, 10000, 0),
    (500, 100, 200, 30000, 10000, 0),
    (101, 0, 101, 5000, 10000, 50),
    (2**63-1, 0, 2**63-1, 120000, 10000, 0),
])
def test_treasury_integer_contract(cash, capital, cost, reserve, payout, expected):
    assert treasury_dividend(cash_cents=cash, contributed_cash_cents=capital,
        operating_cost_cents=cost, reserve_periods_bps=reserve,
        surplus_payout_bps=payout) == expected


@pytest.mark.parametrize("changes", [
    {"capital_enabled": True}, {"cost_basis_accounting_enabled": True},
    {"credit_enabled": True}, {"firm_lifecycle_enabled": True},
    {"world_genesis": {}}, {"treasury_distribution": dict(POLICY, reserve_periods_bps=-1)},
    {"treasury_distribution": dict(POLICY, surplus_payout_bps=True)},
])
def test_unsupported_or_invalid_treasury_configuration(changes):
    c = replace(Scenario(name="invalid", treasury_distribution=POLICY), **changes)
    with pytest.raises(ValueError, match="treasury distribution"):
        c.validate()


def test_legacy_config_shape_and_initial_state():
    c = Scenario(name="legacy", population=100)
    assert "treasury_distribution" not in c.to_dict()
    a, b = Simulation(c), Simulation(replace(c, treasury_distribution=POLICY))
    np.testing.assert_array_equal(a.state.household_cash, b.state.household_cash)
    np.testing.assert_array_equal(a.state.firm_cash, b.state.firm_cash)
    np.testing.assert_array_equal(a.state.skills, b.state.skills)
    assert a.rng.bit_generator.state == b.rng.bit_generator.state


def test_transaction_oracle_and_conservation():
    c = Scenario(name="treasury", population=100, transaction_trace=True,
                 initial_firm_cash_cents=10000, treasury_distribution=POLICY)
    sim = Simulation(c)
    for _ in range(12):
        opening = list(map(int, sim.state.firm_cash))
        period = sim.step()
        for f, initial in enumerate(opening):
            incoming = sum(e["cents"] for e in period.transactions
                           if e["destination"] == "firm" and e["destination_id"] == f)
            costs = sum(e["cents"] for e in period.transactions
                        if e["source"] == "firm" and e["source_id"] == f
                        and e["reason"] in ("wages", "resource_fee"))
            paid = sum(e["cents"] for e in period.transactions
                       if e["source"] == "firm" and e["source_id"] == f
                       and e["reason"] == "dividend")
            before = initial + incoming - costs
            assert paid == max(0, before - max(c.initial_firm_cash_cents, costs))
            assert int(sim.state.firm_cash[f]) == before - paid
        assert period.metrics["money_discrepancy_cents"] == 0


def test_treasury_checkpoint_and_replay(tmp_path):
    c = Scenario(name="treasury-resume", population=100, steps=4,
                 treasury_distribution=POLICY)
    a, b, whole = (tmp_path / k for k in ("a", "b", "whole"))
    sdk.run(c, a, steps=2, audit_ledger=True)
    sdk.resume(a / "checkpoint.npz", b, steps=2)
    sdk.run(c, whole, audit_ledger=True)
    assert sdk.audit_run(a)["exact_replay"] and sdk.audit_run(b)["exact_replay"]
    assert sdk.inspect_run(a)["observations"] + sdk.inspect_run(b)["observations"] == sdk.inspect_run(whole)["observations"]
    assert sdk._checkpoint_content(b / "checkpoint.npz") == sdk._checkpoint_content(whole / "checkpoint.npz")
