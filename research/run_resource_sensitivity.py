"""E5: resource-endowment sensitivity under a frozen economic contract."""
from __future__ import annotations
import argparse
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory

import numpy as np
from civitas.engine import Simulation
from civitas.experiments import atomic_json, canonical, digest, read_json, runtime
from civitas.model import Scenario
from civitas.persistence import checkpoint_load, checkpoint_save
from research.run_treasury_factorial import paired_initial, POLICY
from research.run_incremental_consumption import FIELDS, KEYS
from research.qualify_incremental_1000 import POLICY_CASH

MULTIPLIERS = (1, 3, 5, 6, 8, 10, 20, 100)
SEEDS = (42, 101, 102)
PERIODS = 1000
CHECKPOINTS = (1, 12, 30, 60, 120, 180, 240, 300, 400, 500, 600, 700, 800, 900, 1000)


def verify_resource(opening, row, capacity):
    """Independent stock-flow and exact rational logistic oracle.

    The engine evaluates the logistic term in binary floating point; at an
    integer boundary its floor can differ by one from the exact rational.
    Never tolerate any stock-flow residual or capacity violation.
    """
    regen, used, closing = (row[k] for k in
        ("resource_regenerated", "resource_extracted", "resource_stock"))
    assert all(type(v) is int and v >= 0 for v in (opening, regen, used, closing))
    assert 0 <= opening <= capacity and closing <= capacity
    expected = opening * (capacity - opening) // (40 * capacity)
    assert abs(regen - expected) <= 1
    assert regen <= min(capacity - opening, capacity // 160)
    assert used <= opening + regen and closing == opening + regen - used
    if opening == 0:
        assert regen == used == closing == 0


def screen(rows):
    if len(rows) < 60:
        raise ValueError("at least 60 periods required")
    def avg(part):
        return {k: mean(m[k] for m in part) for k in KEYS}
    first, last = avg(rows[:30]), avg(rows[-30:])
    ratios = {k: last[k] / first[k] if first[k] else None for k in KEYS}
    windows = [dict(start=i+1, end=i+30, **avg(rows[i:i+30]))
               for i in range(len(rows)-29)]
    min_roll = {k: min(w[k] for w in windows if w["start"] >= 31) for k in KEYS}
    survival = all(v is not None and v >= .8 for v in ratios.values()) and last["employment_rate"] >= .3
    return dict(first30=first, last30=last, ratios=ratios,
        survival_screen=survival, rolling_employment_gate=min_roll["employment_rate"] >= .3,
        min_rolling30_after_warmup=min_roll), windows


def build(seed, multiplier, *, allow_new_seed=False):
    if type(multiplier) is not int or multiplier not in MULTIPLIERS:
        raise ValueError("unknown resource multiplier")
    if type(seed) is not int or seed < 0 or (seed not in SEEDS and not allow_new_seed):
        raise ValueError("unknown E5 seed")
    base = replace(Scenario.from_file("scenarios/market.json"), seed=seed,
                   steps=PERIODS, treasury_distribution=POLICY)
    ref = paired_initial(base, Simulation(base), 1.0, .02)
    c = replace(ref.scenario, initial_resource=base.initial_resource*multiplier,
                resource_capacity=base.resource_capacity*multiplier, budget_demand=POLICY_CASH)
    s = deepcopy(ref.state)
    s.resource = s.initial_resource = c.initial_resource
    s.prior_dividends_cents = np.zeros(len(s.household_cash), dtype=np.int64)
    sim = Simulation(c, state=s, rng_state=deepcopy(ref.rng.bit_generator.state))
    normalized = c.to_dict()
    for k in ("initial_resource", "resource_capacity"):
        normalized.pop(k)
    nonresource = digest(dict(config=normalized, cash=s.household_cash.tolist(),
        firms=s.firm_cash.tolist(), skills=s.skills.tolist(), participation=s.participation.tolist(),
        prices=s.prices.tolist(), owners=[x.tolist() for x in s.firm_owner_households],
        rng=sim.rng.bit_generator.state))
    return sim, nonresource


def run(seed, multiplier):
    sim, fingerprint = build(seed, multiplier)
    c, s = sim.scenario, sim.state
    rows = []
    money = s.initial_total_money
    opening = s.resource
    restart_verified = False
    probe = None
    for t in range(1, PERIODS+1):
        m = sim.step().metrics
        assert m["step"] == t and m["total_money_cents"] == money
        assert all(v == 0 for k,v in m.items() if "discrepancy" in k and v is not None)
        verify_resource(opening, m, c.resource_capacity)
        opening = m["resource_stock"]
        assert opening == sim.state.resource
        rows.append(dict(m, firm_cash_cents=sum(map(int,sim.state.firm_cash)),
            # Independent quote-index proxy for the original one-of-each basket.
            quote_index=float(np.mean(sim.state.prices))/float(np.mean(
                [q.price_cents for q in c.sectors]))))
        if t == 500:
            with TemporaryDirectory() as d:
                path = Path(d)/"checkpoint.npz"
                checkpoint_save(path,c,sim.state,sim.rng.bit_generator.state)
                config,loaded,rng = checkpoint_load(path)
                assert config.to_dict() == c.to_dict()
                probe = Simulation(config,state=loaded,rng_state=rng)
        elif 500 < t <= 520:
            assert probe.step().metrics == m
            assert probe.rng.bit_generator.state == sim.rng.bit_generator.state
            if t == 520:
                with TemporaryDirectory() as d:
                    pa,pb = Path(d)/"a.npz",Path(d)/"b.npz"
                    checkpoint_save(pa,c,sim.state,sim.rng.bit_generator.state)
                    checkpoint_save(pb,c,probe.state,probe.rng.bit_generator.state)
                    with np.load(pa,allow_pickle=False) as aa,np.load(pb,allow_pickle=False) as bb:
                        assert set(aa.files)==set(bb.files)
                        assert all(np.array_equal(aa[k],bb[k]) for k in aa.files)
                restart_verified = True
                probe = None
    summary, windows = screen(rows)
    checkpoints = {str(t): {k: rows[t-1].get(k,0) for k in FIELDS} for t in CHECKPOINTS}
    prior_match = None
    end_rng = digest(sim.rng.bit_generator.state)
    if multiplier == 100:
        prior = read_json(Path("docs/implementation/incremental-1000-results.json"))
        old = next(x for x in prior["rows"] if x["seed"] == seed)
        prior_match = (all(summary[k] == old[k] for k in ("first30","last30","ratios",
                      "min_rolling30_after_warmup","survival_screen","rolling_employment_gate"))
                       and end_rng == old["end_rng_sha256"] and checkpoints == old["checkpoints"])
        assert prior_match, "100x reference does not replicate"
    last = rows[-100:]
    extraction = sum(m["resource_extracted"] for m in rows)
    regeneration = sum(m["resource_regenerated"] for m in rows)
    assert c.initial_resource + regeneration - extraction == rows[-1]["resource_stock"]
    last_extraction = sum(m["resource_extracted"] for m in last)
    last_regeneration = sum(m["resource_regenerated"] for m in last)
    assert rows[-101]["resource_stock"] + last_regeneration - last_extraction == rows[-1]["resource_stock"]
    summary.update(seed=seed,multiplier=multiplier,periods=PERIODS,
        qualification_pass=summary["survival_screen"] and summary["rolling_employment_gate"] and restart_verified,
        restart_verified=restart_verified,reference_100x_match=prior_match,
        zero_accounting_residuals=True,nonresource_opening_sha256=fingerprint,
        end_rng_sha256=end_rng,total_money_cents=money,
        resource_capacity=c.resource_capacity,initial_resource=c.initial_resource,
        maximum_theoretical_regeneration=c.resource_capacity//160,
        min_resource_stock=min(m["resource_stock"] for m in rows),
        first_zero_resource_period=next((m["step"] for m in rows if m["resource_stock"]==0),None),
        total_extraction=extraction,total_regeneration=regeneration,
        last100_extraction=last_extraction/100,last100_regeneration=last_regeneration/100,
        last100_net_stock_change=last_regeneration-last_extraction,
        last100_employment=mean(m["employment_rate"] for m in last),
        last100_price_mean_cents=mean(m["quoted_price_mean_cents"] for m in last),
        last100_firm_cash_share=mean(m["firm_cash_cents"]/money for m in last),
        end_resource_fraction=rows[-1]["resource_stock"]/c.resource_capacity,
        end_quote_index=rows[-1]["quote_index"],
        end_inverse_quote_index=1/rows[-1]["quote_index"],
        checkpoints=checkpoints)
    return dict(config=c.to_dict(),summary=summary,runtime=runtime(),metrics=rows,rolling30=windows)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed",type=int,choices=SEEDS,required=True)
    parser.add_argument("--multiplier",type=int,choices=MULTIPLIERS,required=True)
    parser.add_argument("--output",type=Path,required=True)
    a = parser.parse_args()
    if a.output.exists():
        raise ValueError("require new output")
    result = run(a.seed,a.multiplier)
    atomic_json(a.output,result)
    print("E5_RESULT "+canonical(result["summary"]).decode(),flush=True)

if __name__ == "__main__":
    main()
