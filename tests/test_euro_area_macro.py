from dataclasses import replace

import numpy as np
import pytest

from civitas.engine import Simulation
from civitas.euro_area_genesis import (ASSUMPTIONS, FREE_PARAMETERS, lognormal_sigma_for_gini, plan,
                                       quarterly_rate_bps, scenario, wealth_vector)
from civitas.macro_behaviour import planned_units, propensities, purchase_order
from civitas.persistence import checkpoint_load, checkpoint_save
from civitas.reality_gap import load_targets, target_value
from civitas.world_genesis import state_fingerprint


def gini(x):
    x = np.sort(np.asarray(x, dtype=float))
    n = len(x)
    return float((2 * np.arange(1, n + 1) - n - 1) @ x / (n * x.sum()))


def test_plan_reproduces_sourced_shares_and_employment():
    t = load_targets()
    p = plan(2000, t)
    pf, pp = ASSUMPTIONS["prices_cents"][0][2], ASSUMPTIONS["prices_cents"][0][1]
    w = ASSUMPTIONS["wage_cents_per_worker_quarter"][0]
    c = p["household_final_units"] * pf
    g = p["government_final_units"] * pf + p["public_workers"] * w
    i = p["investment_part_units"] * pp
    total = c + g + i
    assert c / total == pytest.approx(target_value(t, "consumption_share_of_absorption"), abs=2e-3)
    assert g / total == pytest.approx(target_value(t, "government_consumption_share_of_absorption"), abs=2e-3)
    assert i / total == pytest.approx(target_value(t, "investment_share_of_absorption"), abs=2e-3)
    assert p["employment"] == round(p["labour_force"] * (1 - 0.065))
    q = ASSUMPTIONS["productivity_units_per_worker"][0]
    private = (3 * p["final_output_units"] + 2 * p["investment_part_units"]) / q
    assert private + p["public_workers"] == pytest.approx(p["employment"], abs=2)


def test_wealth_vector_is_exact_and_matches_target_gini():
    v = wealth_vector(3, 20000, 10**9, 0.73)
    assert sum(v) == 10**9 and min(v) >= 0
    assert gini(v) == pytest.approx(0.73, abs=0.03)
    assert wealth_vector(3, 50, 1000, 0.73) == wealth_vector(3, 50, 1000, 0.73)
    with pytest.raises(ValueError):
        lognormal_sigma_for_gini(1.0)


def test_rates_and_free_parameter_bounds():
    assert quarterly_rate_bps(0.0275) == 68
    with pytest.raises(ValueError):
        scenario(households=20, steps=2, params={"dividend_share": 2.0})
    with pytest.raises(ValueError):
        scenario(households=20, steps=2, params={"unknown": 1})
    for name, (default, lo, hi, meaning) in FREE_PARAMETERS.items():
        assert lo <= default <= hi and meaning


def test_propensities_are_deterministic_bounded_and_rng_independent():
    c = scenario(households=50, steps=2)
    a, b = propensities(c, 50)
    lo, hi = c.macro_behaviour_policy["consumption"]["mpc_income_bps"]
    assert a.min() >= lo and a.max() <= hi and len(set(a.tolist())) > 10
    assert (propensities(c, 50)[0] == a).all() and (propensities(c, 50)[1] == b).all()
    assert not (propensities(replace(c, seed=c.seed + 1), 50)[0] == a).all()


def test_units_round_to_nearest_and_order_is_round_robin():
    c = scenario(households=10, steps=2)
    units = planned_units(c, np.array([0, 249, 250, 749, 10**9]), 2, 500)
    assert units.tolist() == [0, 0, 1, 1, 50]
    assert purchase_order([2, 0, 1], np.array([2, 0, 1])) == [2, 0, 0]


@pytest.mark.parametrize("bad", [
    {"schema_version": 2},
    {"schema_version": 1, "consumption": {"mpc_income_bps": [9000, 8000], "mpc_wealth_bps": [0, 1],
                                          "sector_weights_bps": [0, 0, 10000], "max_units_per_sector": 1}},
    {"schema_version": 1, "initial_household_wealth_cents": [1, 2]},
    {"schema_version": 1, "opening_inventory_units": [1, 2]},
    {"schema_version": 1, "surprise": True},
])
def test_invalid_behaviour_policies_are_rejected(bad):
    c = scenario(households=10, steps=2)
    with pytest.raises(ValueError):
        replace(c, macro_behaviour_policy=bad).validate()


def test_budget_rule_spends_within_budget_cash_and_audits_hold(tmp_path):
    c = scenario(households=60, firms_per_sector=3, steps=6)
    s = Simulation(c)
    # Owner households pay in the banks' opening capital at genesis (a real transfer).
    assert (int(s.state.household_cash.sum()) + c.banking["initial_capital_cents"]
            == sum(c.macro_behaviour_policy["initial_household_wealth_cents"]))
    assert int(s.state.cumulative_output.sum()) == 3 * sum(c.macro_behaviour_policy["opening_inventory_units"])
    for t in range(6):
        p = s.step()
        m = p.metrics
        assert m["money_discrepancy_cents"] == m["goods_discrepancy_units"] == m["loan_discrepancy_cents"] == 0
        spent = sum(e["price_cents"] for e in p.physical_transactions if e["kind"] == "consumer_sale")
        slack = 60 * (min(int(x) for x in s.state.prices[6:9]) + 1)  # at most half a unit per household
        assert spent <= m["household_consumption_budget_cents"] + slack
        assert m["household_consumption_budget_cents"] == (m["household_budget_from_income_cents"]
                                                            + m["household_budget_from_wealth_cents"])
        if t == 2:
            path = tmp_path / "eu.npz"
            checkpoint_save(path, c, s.state, s.rng.bit_generator.state)
            cfg, state, rng = checkpoint_load(path)
            other = Simulation(cfg, state=state, rng_state=rng)
        elif t > 2:
            q = other.step()
            assert q.metrics == p.metrics and state_fingerprint(other.state) == state_fingerprint(s.state)


def test_disabled_rule_keeps_legacy_serialisation():
    c = scenario(households=10, steps=2)
    legacy = replace(c, macro_behaviour_policy=None)
    assert "macro_behaviour_policy" not in legacy.to_dict()
    assert "macro_behaviour_policy" in c.to_dict()
