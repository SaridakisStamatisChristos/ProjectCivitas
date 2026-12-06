from dataclasses import replace
import numpy as np
import pytest
from civitas.budget_demand import allocate_budgets
from civitas.engine import Simulation
from civitas.model import Scenario

TREASURY = dict(version=1, reserve_periods_bps=30000, surplus_payout_bps=10000)
BUDGET = dict(version=1, income_bps=9000, wealth_bps=1000)

def test_budget_split_cash_bound_and_rounding():
    result = allocate_budgets(opening_cash=[1000, 1000, 1000],
        disposable_income=[1000, 1000, 1000], available_cash=[701, 2000, 2000],
        eligible=[[True, False, False], [True, True, False]],
        weights=[2, 3], income_bps=9000, wealth_bps=1000)
    assert result == [[280, 0, 0], [421, 1000, 0]]

def test_budget_requires_treasury_and_preserves_legacy_serialization():
    c = Scenario(name="test", population=100)
    assert "budget_demand" not in c.to_dict()
    with pytest.raises(ValueError, match="budget demand"):
        replace(c, budget_demand=BUDGET).validate()

def test_multiunit_and_independent_physical_audit():
    c = Scenario(name="multiunit", population=100, household_size=2,
        initial_household_cash_cents=1000000, initial_firm_cash_cents=1000000,
        treasury_distribution=TREASURY, budget_demand=BUDGET, transaction_trace=True)
    sim = Simulation(c)
    control = Simulation(replace(c, budget_demand=None))
    for _ in range(3):
        p = sim.step()
        control.step()
        assert p.metrics["money_discrepancy_cents"] == 0
        assert p.metrics["goods_discrepancy_units"] == 0
        assert sim.rng.bit_generator.state == control.rng.bit_generator.state
        sales = [e for e in p.physical_transactions if e["kind"] == "consumer_sale"]
        if any(sum(1 for x in sales if x["household"] == e["household"]
                   and x["firm"] // c.firms_per_sector == e["firm"] // c.firms_per_sector) > 1 for e in sales):
            return
    pytest.fail("no multiunit household-sector purchase observed")
