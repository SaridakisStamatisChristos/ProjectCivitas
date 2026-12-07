"""C2: matched fulfilled capital-goods forecast feedback; compare durable C1 controls."""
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
from civitas.persistence import checkpoint_load, checkpoint_save
from research.run_e8c_capital_maintenance import build, capital_gate, CHECKPOINTS
from research.run_incremental_consumption import FIELDS
from research.run_resource_sensitivity import screen, verify_resource
from research.resource_viability import resource_gate

ARM = "d4_p1_e0"
JOBS = {42: 3000, 101: 3000, 102: 3000, 301: 1000, 302: 1000, 303: 1000}
OLD_SEEDS = (42, 101, 102)
CAP_FIELDS = ("capital_stock_units", "capital_added_units", "capital_depreciated_units",
              "capital_interfirm_purchases_cents", "firm_cost_basis_earnings_cents",
              "firm_book_equity_discrepancy_cents")
CASH_FIELDS = ("firm_cash_cents", "household_cash_cents", "dividends_cents",
               "firm_capital_units", "inventory_units_by_firm",
               "unmet_budget_demand_units", "unmet_stock_demand_units")


def summarize(rows, c, initial_capital, money, fingerprint, rng, restart, seed):
    n = len(rows)
    summary, windows = screen(rows)
    last = rows[-100:]
    extraction = sum(m["resource_extracted"] for m in last)
    final = rows[-1]["capital_stock_units"]
    opening_late = rows[-101]["capital_stock_units"]
    min_firm = min(m["min_firm_capital"] for m in last)
    ecological = resource_gate(final_stock=rows[-1]["resource_stock"],
                               capacity=c.resource_capacity, extraction_total=extraction)
    economic = summary["survival_screen"] and summary["rolling_employment_gate"] and restart
    maintenance = capital_gate(final_capital=final, opening_late=opening_late,
                               min_firm_capital=min_firm)
    added = sum(m["capital_added_units"] for m in rows)
    lost = sum(m["capital_depreciated_units"] for m in rows)
    assert initial_capital + added - lost == final
    checkpoints = sorted(set(CHECKPOINTS) | set(range(1100, n+1, 100)))
    checkpoints = [t for t in checkpoints if t <= n]
    summary.update(seed=seed, arm=ARM, periods=n, depreciation_percent=4,
        investment_before_extras=True, preserve_contributed_capital=False,
        economic_pass=economic, resource_gate=ecological, capital_gate=maintenance,
        qualification_pass=economic and ecological and maintenance,
        nondepreciating_diagnostic=False, reference_match=None,
        restart_verified=restart, zero_accounting_residuals=True,
        opening_sha256=fingerprint, end_rng_sha256=rng,
        total_money_cents=money, initial_capital_units=initial_capital,
        final_capital_units=final, capital_at_900=rows[899]["capital_stock_units"],
        min_late_firm_capital=min_firm, total_capital_added=added,
        total_capital_depreciated=lost,
        last100_added=mean(m["capital_added_units"] for m in last),
        last100_depreciated=mean(m["capital_depreciated_units"] for m in last),
        last100_resource_extracted=extraction/100,
        last100_resource_regenerated=mean(m["resource_regenerated"] for m in last),
        end_resource_stock=rows[-1]["resource_stock"],
        last100_firm_cash_share=mean(m["firm_cash_cents"]/money for m in last),
        last100_dividends=mean(m["dividends_cents"] for m in last),
        last100_consumption=mean(m["consumption_units"] for m in last),
        last100_stock_unmet=mean(m["unmet_stock_demand_units"] for m in last),
        total_interfirm_investment_cents=sum(m["capital_interfirm_purchases_cents"] for m in rows),
        checkpoints={str(t): {k:rows[t-1].get(k,0) for k in FIELDS} for t in checkpoints},
        capital_checkpoints={str(t): {k:rows[t-1][k] for k in CAP_FIELDS} for t in checkpoints},
        cash_checkpoints={str(t): {k:rows[t-1][k] for k in CASH_FIELDS} for t in checkpoints})
    return summary, windows


def verify_prefix(actual, old):
    """Compare every durable E8c summary field, not just terminal metrics."""
    missing = set(old) - set(actual)
    unequal = sorted(k for k in old if k in actual and actual[k] != old[k])
    if missing or unequal:
        raise AssertionError(f"frozen prefix mismatch: missing={sorted(missing)}, unequal={unequal}")


def run(seed, output):
    if type(seed) is not int or seed not in JOBS:
        raise ValueError("seed outside preregistered C2 design")
    periods = JOBS[seed]
    ref, fingerprint = build(seed, ARM, allow_new_seed=True)
    c = replace(ref.scenario, capital_demand_feedback="fulfilled_v1")
    sim = Simulation(c,state=deepcopy(ref.state),rng_state=deepcopy(ref.rng.bit_generator.state))
    s = sim.state
    history = read_json(Path("docs/implementation/c1-capital-reference-results.json"))
    controls = {x["summary"]["periods"]:x for job in history["rows"] for x in job["records"]
                if x["summary"]["seed"]==seed}
    assert controls[1000]["summary"]["opening_sha256"]==fingerprint
    initial_capital, money = s.initial_capital_total, s.initial_total_money
    previous_stock, previous_capital = s.resource, initial_capital
    rows, interim, replays = [], {}, []
    probe = None
    prefix_match = None
    # Deliberately retain original Scenario.steps=1000 in the config.
    # Explicit step calls extend the exact frozen process, not its initialization.
    assert c.steps == 1000 and money == 49500000 and initial_capital == 15000
    assert c.resource_capacity == 3600000 and previous_stock == 3000000
    assert c.household_savings_rate == 0 and not c.credit_enabled
    assert c.capital_depreciation_rate == .04 and c.price_adjustment == 0
    for t in range(1, periods+1):
        previous_prices = s.prices.copy()
        m = sim.step().metrics
        assert m["step"] == t and m["total_money_cents"] == money
        assert np.array_equal(previous_prices, s.prices)
        assert all(v == 0 for k,v in m.items() if "discrepancy" in k and v is not None)
        assert m["firm_book_equity_discrepancy_cents"] == 0
        assert m["household_savings_stock_cents"] == m["loan_origination_cents"] == m["loan_repayment_cents"] == m["loan_defaults_cents"] == m["firm_loan_liabilities_cents"] == 0
        verify_resource(previous_stock, m, c.resource_capacity)
        previous_stock = m["resource_stock"]
        assert previous_stock == s.resource
        assert m["capital_stock_units"] == previous_capital + m["capital_added_units"] - m["capital_depreciated_units"]
        previous_capital = m["capital_stock_units"]
        external, internal, household, lagged = (m[k] for k in ("capital_external_forecast_units",
            "capital_internal_forecast_units","capital_feedback_household_sales_units","capital_feedback_lagged_units"))
        assert sum(external)+sum(internal)==m["capital_added_units"]
        assert sum(household)==m["consumption_units"]
        assert all(a+b+c==d for a,b,c,d in zip(external,internal,household,lagged,strict=True))
        assert lagged==s.last_sales.tolist()
        firm_cash, household_cash = sum(map(int,s.firm_cash)), sum(map(int,s.household_cash))
        assert firm_cash + household_cash + m["government_balance_cents"] == money
        assert all(np.all(a >= 0) for a in (s.firm_cash,s.household_cash,s.firm_capital,s.inventory))
        rows.append(dict(m, firm_cash_cents=firm_cash, household_cash_cents=household_cash,
                         min_firm_capital=int(s.firm_capital.min()),
                         firm_capital_units=s.firm_capital.tolist(),
                         inventory_units_by_firm=s.inventory.tolist(),
                         firm_prices_cents=s.prices.tolist()))
        if t % 1000 == 500:
            with TemporaryDirectory() as tmp:
                p=Path(tmp)/"checkpoint.npz"
                checkpoint_save(p,c,s,sim.rng.bit_generator.state)
                cfg,loaded,rng=checkpoint_load(p)
                assert cfg.to_dict()==c.to_dict()
                probe=Simulation(cfg,state=loaded,rng_state=rng)
        elif 500 < t % 1000 <= 520:
            assert probe.step().metrics==m
            assert probe.rng.bit_generator.state==sim.rng.bit_generator.state
            if t % 1000 == 520:
                with TemporaryDirectory() as tmp:
                    pa,pb=Path(tmp)/"a.npz",Path(tmp)/"b.npz"
                    checkpoint_save(pa,c,s,sim.rng.bit_generator.state)
                    checkpoint_save(pb,c,probe.state,probe.rng.bit_generator.state)
                    with np.load(pa,allow_pickle=False) as aa,np.load(pb,allow_pickle=False) as bb:
                        assert set(aa.files)==set(bb.files)
                        assert all(np.array_equal(aa[k],bb[k]) for k in aa.files)
                replays.append(t)
                probe=None
        if t % 1000 == 0:
            summary, windows = summarize(rows,c,initial_capital,money,fingerprint,
                                         digest(sim.rng.bit_generator.state),
                                         len(replays)==t//1000,seed)
            control=controls[t]["summary"]
            assert control["opening_sha256"]==fingerprint
            summary["arm"]="fulfilled_v1"
            summary["control_rng_match"]=summary["end_rng_sha256"]==control["end_rng_sha256"]
            summary["control_qualification_pass"]=control["qualification_pass"]
            summary["control_capital_gate"]=control["capital_gate"]
            late=rows[-100:]
            diagnostic=dict(opening_late_capital=rows[-101]["capital_stock_units"],
                opening_late_firm_capital=rows[-101]["firm_capital_units"],
                final_firm_capital=rows[-1]["firm_capital_units"],
                min_late_firm_capital_by_firm=[min(r["firm_capital_units"][i] for r in late)
                                              for i in range(len(s.firm_capital))],
                resource_net_change=rows[-1]["resource_stock"]-rows[-101]["resource_stock"],
                resource_fraction=rows[-1]["resource_stock"]/c.resource_capacity,
                last100_household_cash=mean(r["household_cash_cents"] for r in late),
                last100_budget_unmet=mean(r["unmet_budget_demand_units"] for r in late),
                replay_periods=list(replays),
                last100_external_units=mean(sum(r["capital_external_forecast_units"]) for r in late),
                last100_internal_units=mean(sum(r["capital_internal_forecast_units"]) for r in late),
                control_final_capital=control["final_capital_units"],
                control_late_employment=control["last30"]["employment_rate"],
                control_late_consumption=control["last100_consumption"],
                control_late_extraction=control["last100_resource_extracted"])
            interim[str(t)]=dict(summary=summary,diagnostics=diagnostic)
            print("C2_RESULT "+canonical(dict(summary=summary,diagnostics=diagnostic,
                                               prefix_match=prefix_match)).decode(),flush=True)
            # Save cumulative complete data at each boundary, including failed economics.
            atomic_json(output,dict(config=c.to_dict(),runtime=runtime(),seed=seed,
                                    planned_periods=periods,completed_periods=t,
                                    prefix_match=prefix_match,interim=interim,
                                    metrics=rows,rolling30=windows))
    return interim


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--seed",type=int,choices=JOBS,required=True)
    parser.add_argument("--output",type=Path,required=True)
    a=parser.parse_args()
    if a.output.exists():
        raise ValueError("require new output")
    run(a.seed,a.output)


if __name__=="__main__":
    main()
