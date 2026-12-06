from dataclasses import replace
import numpy as np
import pytest
from civitas.numeric import I64_MAX, floor_fraction
from civitas.market_rules import updated_price
from civitas.economy_costs import checked_add_i64
from civitas.model import Scenario
from civitas.engine import Simulation
from civitas.finance import CreditFlows, originate

def test_full_fraction_never_rounds_above_balance():
    assert floor_fraction(I64_MAX, 1.0) == I64_MAX
    assert floor_fraction(I64_MAX, 0.1) == I64_MAX // 10
    assert floor_fraction(I64_MAX, 0.0) == 0

def test_large_price_zero_adjustment():
    assert updated_price(current=I64_MAX, stock=0, units_sold=1, excess_threshold=1, adjustment=0, floor=1) == I64_MAX

def test_large_price_exact_reduction():
    assert updated_price(current=I64_MAX, stock=10, units_sold=0, excess_threshold=1, adjustment=.1, floor=1) == I64_MAX * 9 // 10

def test_large_population_rejected_before_float_conversion():
    with pytest.raises(ValueError):
        replace(Scenario(name="test"), population=10**1000).validate()

@pytest.mark.parametrize("field", ["household_region_assignment", "buyer_price_information"])
def test_malformed_rule(field):
    with pytest.raises(ValueError):
        replace(Scenario(name="test"), **{field: []}).validate()

def test_cost_basis_rejects_noninteger():
    with pytest.raises(ValueError):
        checked_add_i64(1, 0.5)

def test_origination_rejects_negative_firm_before_mutating():
    sim = Simulation(Scenario(name="test", population=8))
    s = sim.state
    before = s.firm_cash.copy()
    with pytest.raises(ValueError):
        originate(s, -1, 0, np.zeros(len(s.household_cash), dtype=np.int64), CreditFlows.empty(s))
    np.testing.assert_array_equal(s.firm_cash, before)
