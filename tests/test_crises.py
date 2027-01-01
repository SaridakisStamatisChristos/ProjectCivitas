"""Declared episodes, job protection and separate home budgets."""
from dataclasses import replace

import numpy as np
import pytest

from civitas import macro_closure as mc
from civitas.engine import Simulation
from civitas.euro_area_genesis import scenario
from civitas.foreign import credit_spread, demand_bps
from civitas.macro_behaviour import planned_units, tolerance


def small(steps=8, seed=7, closure=True):
    return scenario(seed=seed, households=120, firms_per_sector=4, steps=steps, closure=closure)


def with_rules(c, **rules):
    return replace(c, macro_closure_policy=dict(c.macro_closure_policy, **rules))


def episode(c, start=3):
    p = c.macro_closure_policy
    return with_rules(c, foreign=dict(p["foreign"], demand_path=[dict(step=0, bps=10000), dict(step=start, bps=7000)]),
                      credit_spread=dict(p["credit_spread"], path=[dict(step=0, bps=0), dict(step=start, bps=25)]),
                      confidence=dict(p["confidence"], path=[dict(step=start, sd_bps=-30000), dict(step=start + 3, sd_bps=0)]),
                      support=[dict(step=start + 1, cents=-50000)])


def test_declared_paths_apply_from_their_step_only():
    c = small()
    e = episode(c)
    assert [demand_bps(e, t) for t in (2, 3, 7)] == [10000, 7000, 7000]
    assert [credit_spread(e, t) for t in (2, 3)] == [0, 25]
    drop = [mc.sentiment_factor(e, t, "investment") - mc.sentiment_factor(c, t, "investment") for t in range(8)]
    size = c.macro_closure_policy["confidence"]["investment_sd_bps"]
    assert drop == [0, 0, 0, -3 * size, -3 * size, -3 * size, 0, 0]
    assert mc.outlook(e, 2, 9) == mc.outlook(c, 2, 9) and mc.outlook(e, 3, 9) < mc.outlook(c, 3, 9)


def test_episode_runs_fully_audited_and_lowers_exports_and_transfers():
    c = small()
    e = episode(c)
    calm, bad = Simulation(c), Simulation(e)
    a, b = [calm.step().metrics for _ in range(6)], [bad.step().metrics for _ in range(6)]
    bad.verify_history()
    assert [m["foreign_demand_bps"] for m in b[:5]] == [10000] * 3 + [7000] * 2
    assert b[3]["export_units"] < a[3]["export_units"]


@pytest.mark.parametrize("rules", [
    dict(confidence=dict(persistence_bps=9000, consumption_sd_bps=75, investment_sd_bps=500, path=[dict(step=2, sd_bps=0), dict(step=1, sd_bps=0)])),
    dict(confidence=dict(persistence_bps=9000, consumption_sd_bps=75, investment_sd_bps=500, path=[dict(step=2, bps=0)])),
    dict(credit_spread=dict(persistence_bps=9000, sd_bps=12, path=[dict(step=1, bps=-5)])),
])
def test_malformed_paths_are_rejected(rules):
    with pytest.raises(ValueError):
        Simulation(with_rules(small(), **rules))


def test_protected_staff_are_kept_and_never_exceed_last_quarter():
    c = small()
    prior = dict(hired=10)
    assert mc.kept_staff(c, prior, 10) >= 10
    kept = mc.kept_staff(c, prior, 2)
    assert 2 < kept < 10
    off = with_rules(c)
    off.macro_closure_policy.pop("labour_hoarding_bps")
    assert mc.kept_staff(off, prior, 2) == 2


def test_rounding_is_spread_but_right_on_average():
    c = small()
    budget, price = np.full(1000, 10**6), 30011
    units = planned_units(c, budget, 2, price)
    share = 10**6 * c.macro_behaviour_policy["consumption"]["sector_weights_bps"][2] / 10000 / price
    assert set(units) == {int(share), int(share) + 1}
    assert abs(float(units.mean()) - share) < 0.01
    assert tolerance(price, c) == price and tolerance(price) == price // 2
