"""C3: predeclared single-seed capped locked/reversible reserve screen."""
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
SEED=42
ARMS={'zero':(0,None,False),'uncapped10':(10,None,False),
      **{f'{mode}{rate}':(rate,4500,mode=='reversible')
         for mode in ('locked','reversible') for rate in (5,10,15)}}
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


def run(arm, output):
    if arm not in ARMS:
        raise ValueError('unknown C3 arm')
    seed,periods=SEED,1000
    rate,target,withdrawal=ARMS[arm]
    ref,fingerprint=build(seed,ARM)
    c=ref.scenario if arm=='zero' else replace(ref.scenario,household_savings_rate=rate/100,
        savings_emergency_food_enabled=withdrawal,
        reserve_savings=dict(version=1,target_cents=target,withdrawal=withdrawal))
    sim=Simulation(c,state=deepcopy(ref.state),rng_state=deepcopy(ref.rng.bit_generator.state))
    s=sim.state
    assert c.capital_demand_feedback is None
    opening_savings=0
    initial_capital, money = s.initial_capital_total, s.initial_total_money
    previous_stock, previous_capital = s.resource, initial_capital
    rows, interim, replays = [], {}, []
    probe = None
    prefix_match = None
    # Deliberately retain original Scenario.steps=1000 in the config.
    # Explicit step calls extend the exact frozen process, not its initialization.
    assert c.steps == 1000 and money == 49500000 and initial_capital == 15000
    assert c.resource_capacity == 3600000 and previous_stock == 3000000
    assert not c.credit_enabled
    assert c.capital_depreciation_rate == .04 and c.price_adjustment == 0
    for t in range(1, periods+1):
        previous_prices = s.prices.copy()
        m = sim.step().metrics
        assert m["step"] == t and m["total_money_cents"] == money
        assert np.array_equal(previous_prices, s.prices)
        assert all(v == 0 for k,v in m.items() if "discrepancy" in k and v is not None)
        assert m["firm_book_equity_discrepancy_cents"] == 0
        assert m["loan_origination_cents"] == m["loan_repayment_cents"] == m["loan_defaults_cents"] == m["firm_loan_liabilities_cents"] == 0
        saved=m["household_savings_stock_cents"]
        deposits=m["household_savings_deposited_cents"]
        withdrawals=m["household_savings_withdrawn_cents"]
        assert saved==opening_savings+deposits-withdrawals==sum(map(int,s.household_savings))
        assert 0<=withdrawals<=opening_savings and 0<=saved<=money
        if not withdrawal: assert withdrawals==0
        if arm=="zero": assert deposits==saved==0
        if target is not None: assert np.all(s.household_savings<=target)
        assert np.all(s.prior_dividends_cents<=s.household_cash)
        opening_savings=saved
        verify_resource(previous_stock, m, c.resource_capacity)
        previous_stock = m["resource_stock"]
        assert previous_stock == s.resource
        assert m["capital_stock_units"] == previous_capital + m["capital_added_units"] - m["capital_depreciated_units"]
        previous_capital = m["capital_stock_units"]
        firm_cash, household_cash = sum(map(int,s.firm_cash)), sum(map(int,s.household_cash))
        assert firm_cash + household_cash + saved + m["government_balance_cents"] == money
        assert all(np.all(a >= 0) for a in (s.firm_cash,s.household_cash,s.household_savings,s.firm_capital,s.inventory))
        rows.append(dict(m, firm_cash_cents=firm_cash, household_cash_cents=household_cash,
                         min_firm_capital=int(s.firm_capital.min()),
                         firm_capital_units=s.firm_capital.tolist(),
                         inventory_units_by_firm=s.inventory.tolist(),
                         firm_prices_cents=s.prices.tolist(),
                         saving_households=int(np.count_nonzero(s.household_savings)),
                         median_savings_cents=float(np.median(s.household_savings)),
                         circulating_cash_cents=money-saved))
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
            if arm=='zero':
                old=next(x for x in read_json(Path(f"docs/implementation/e8c-evidence/seed-{seed}.json"))
                         if x["arm"]==ARM)
                verify_prefix(summary,old)
                prefix_match=True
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
                replay_periods=list(replays))
            income=sum(r['disposable_income_total_cents'] for r in late)
            gross=sum(r['household_savings_deposited_cents'] for r in late)
            drawn=sum(r['household_savings_withdrawn_cents'] for r in late)
            positive=min(r['household_savings_stock_cents'] for r in late)>0
            # Positive reserve must be persistent, with observed access in reversible arms.
            access=drawn>0 if withdrawal else False
            diagnostic.update(last100_gross_deposits=gross,last100_withdrawals=drawn,
                last100_net_saving_rate=(gross-drawn)/income if income>0 else None,
                last100_gross_saving_rate=gross/income if income>0 else None,
                last100_min_savings_stock=min(r['household_savings_stock_cents'] for r in late),
                last100_mean_savings_stock=mean(r['household_savings_stock_cents'] for r in late),
                last100_mean_saving_households=mean(r['saving_households'] for r in late),
                last100_mean_circulating_cash=mean(r['circulating_cash_cents'] for r in late),
                total_withdrawals=sum(r['household_savings_withdrawn_cents'] for r in rows),
                final_savings_stock=saved,final_median_savings_cents=rows[-1]['median_savings_cents'])
            summary.update(arm=arm,rate_percent=rate,target_cents=target,withdrawal_enabled=withdrawal,
                persistent_savings=positive,late_access_observed=access,
                savings_candidate_pass=summary['qualification_pass'] and positive and access)
            interim[str(t)]=dict(summary=summary,diagnostics=diagnostic)
            print("C3_RESULT "+canonical(dict(summary=summary,diagnostics=diagnostic,
                                               prefix_match=prefix_match)).decode(),flush=True)
            # Save cumulative complete data at each boundary, including failed economics.
            atomic_json(output,dict(config=c.to_dict(),runtime=runtime(),seed=seed,
                                    arm=arm,planned_periods=periods,completed_periods=t,
                                    prefix_match=prefix_match,interim=interim,
                                    metrics=rows,rolling30=windows))
    return interim


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--arm",choices=ARMS,required=True)
    parser.add_argument("--output",type=Path,required=True)
    a=parser.parse_args()
    if a.output.exists():
        raise ValueError("require new output")
    run(a.arm,a.output)


if __name__=="__main__":
    main()
