"""Adversarial numeric regression: exact independent integer oracles."""
from copy import deepcopy
from dataclasses import replace
import numpy as np
import pytest

from civitas.engine import Simulation
from civitas.model import Scenario, Sector
from civitas.numeric import I64_MAX, add_at, add_nonnegative, exact_dot, exact_sum, floor_stock_fraction


def test_reductions_do_not_wrap():
    values = np.array([I64_MAX, I64_MAX], dtype=np.int64)
    assert exact_sum(values) == 2 * I64_MAX
    assert exact_dot(values, values) == 2 * I64_MAX ** 2


def test_checked_increments_fail_before_mutation():
    a = np.array([I64_MAX, 2], dtype=np.int64)
    before = a.copy()
    with pytest.raises(OverflowError):
        add_at(a, 0, 1)
    with pytest.raises(OverflowError):
        add_nonnegative(a, np.array([1, 1], dtype=np.int64))
    np.testing.assert_array_equal(a, before)


def test_stock_fraction_at_storage_limit():
    a = np.array([I64_MAX], dtype=np.int64)
    assert floor_stock_fraction(a, 1.0)[0] == I64_MAX
    assert floor_stock_fraction(a, 0.5)[0] == I64_MAX // 2


def test_period_failure_restores_all_authoritative_state_and_rng(monkeypatch):
    sim = Simulation(Scenario(name="rollback", population=32, transaction_trace=True))
    control = Simulation(sim.scenario)
    before = deepcopy(sim.state)
    rng = deepcopy(sim.rng.bit_generator.state)
    state_identity = sim.state
    cash_reference = sim.state.household_cash
    real = sim._step
    def fail_late():
        real()
        raise OverflowError("injected late rejection")
    with monkeypatch.context() as m:
        m.setattr(sim, "_step", fail_late)
        with pytest.raises(OverflowError, match="late rejection"):
            sim.step()
    assert sim.state is state_identity
    assert sim.state.household_cash is cash_reference
    for name, value in vars(before).items():
        actual = getattr(sim.state, name)
        if isinstance(value, np.ndarray):
            np.testing.assert_array_equal(actual, value)
        elif name == "firm_owner_households":
            for a, b in zip(actual, value, strict=True):
                np.testing.assert_array_equal(a, b)
        else:
            assert actual == value, name
    assert sim.rng.bit_generator.state == rng
    assert sim.step().metrics == control.step().metrics


def test_large_resource_cost_cannot_wrap_to_phantom_production():
    c = Scenario(name="resource", population=12, household_size=1, firms_per_sector=1,
                 labor_participation=1.0, initial_resource=I64_MAX,
                 resource_capacity=I64_MAX, regeneration_rate=0.0,
                 sectors=(Sector("food", 1.0, 10, 0, 2.0, I64_MAX),))
    sim = Simulation(c)
    result = sim.step().metrics
    assert result["production_units"] == 1
    assert result["resource_extracted"] == I64_MAX
    assert result["resource_stock"] == 0
    assert result["resource_discrepancy_units"] == 0


def test_unbounded_repricing_rejected_atomically(monkeypatch):
    sim = Simulation(Scenario(name="price", population=32))
    prior = deepcopy(sim.rng.bit_generator.state)
    old = sim.state.household_cash.copy()
    monkeypatch.setattr("civitas.engine.updated_price", lambda **kwargs: I64_MAX + 1)
    with pytest.raises(OverflowError):
        sim.step()
    assert sim.state.step == 0
    assert sim.rng.bit_generator.state == prior
    np.testing.assert_array_equal(sim.state.household_cash, old)


def test_zero_transfer_still_validates_accounts():
    sim = Simulation(Scenario(name="zero", population=4))
    with pytest.raises(IndexError):
        sim.state.transfer("household", -1, "firm", 0, 0, "invalid")
    with pytest.raises(ValueError):
        sim.state.transfer("household", 0, "firm", 0, True, "invalid")


def test_config_rejects_price_floor_above_storage():
    with pytest.raises(ValueError, match="price_floor_cents"):
        replace(Scenario(name="invalid"), price_floor_cents=I64_MAX + 1).validate()
