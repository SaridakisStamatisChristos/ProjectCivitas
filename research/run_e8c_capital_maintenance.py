"""E8c: factorial capital-maintenance ablation with no saving or debt."""
from __future__ import annotations
import argparse
from copy import deepcopy
from dataclasses import replace
from itertools import product
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory
import numpy as np
from civitas.engine import Simulation
from civitas.experiments import atomic_json,canonical,digest,read_json,runtime
from civitas.persistence import checkpoint_save,checkpoint_load
from research.run_e8b_capital_investment import build as capital_reference
from research.run_resource_sensitivity import screen,verify_resource
from research.resource_viability import resource_gate
from research.run_incremental_consumption import FIELDS

ARMS={f"d{d}_p{p}_e{e}": (d,p,e) for d,p,e in product((0,4),(0,1),(0,1))}
SEEDS=(42,101,102)
PERIODS=1000
CHECKPOINTS=(1,12,30,60,120,180,240,300,400,500,600,700,800,900,1000)
BASELINE="d4_p0_e1"


def build(seed,arm,*,allow_new_seed=False):
    if type(arm) is not str or arm not in ARMS:
        raise ValueError("unknown E8c arm")
    ref,fingerprint=capital_reference(seed,"fixed_zero",allow_new_seed=allow_new_seed)
    d,p,e=ARMS[arm]
    c=replace(ref.scenario,capital_depreciation_rate=d/100,
        capital_maintenance=None if arm==BASELINE else dict(
            version=1,investment_before_extras=bool(p),preserve_contributed_capital=bool(e)))
    return Simulation(c,state=deepcopy(ref.state),rng_state=deepcopy(ref.rng.bit_generator.state)),fingerprint


def capital_gate(*, final_capital, opening_late, min_firm_capital):
    """Finite late-window maintenance, <=1% net loss, no extinct firm stock."""
    if any(type(x) is not int or x<0 for x in (final_capital,opening_late,min_firm_capital)):
        raise ValueError("invalid capital stock")
    return opening_late>0 and min_firm_capital>0 and 100*final_capital>=99*opening_late


def run(seed,arm):
    sim,fingerprint=build(seed,arm)
    c,s=sim.scenario,sim.state
    initial_capital=s.initial_capital_total
    money=s.initial_total_money
    previous_stock=s.resource
    previous_capital=initial_capital
    rows=[]
    probe=None
    restart=False
    opening_late=None
    for t in range(1,PERIODS+1):
        previous_prices=s.prices.copy()
        q=sim.step()
        m=q.metrics
        assert m["step"]==t and m["total_money_cents"]==money
        assert np.array_equal(previous_prices,s.prices)
        assert all(v==0 for k,v in m.items() if "discrepancy" in k and v is not None)
        assert m["firm_book_equity_discrepancy_cents"]==0
        assert m["household_savings_stock_cents"]==m["loan_origination_cents"]==m["loan_repayment_cents"]==m["loan_defaults_cents"]==m["firm_loan_liabilities_cents"]==0
        verify_resource(previous_stock,m,c.resource_capacity)
        previous_stock=m["resource_stock"]
        assert m["capital_stock_units"]==previous_capital+m["capital_added_units"]-m["capital_depreciated_units"]
        previous_capital=m["capital_stock_units"]
        if c.capital_depreciation_rate==0:
            assert m["capital_depreciated_units"]==0
        if t==900:
            opening_late=previous_capital
        rows.append(dict(m,firm_cash_cents=sum(map(int,s.firm_cash)),
            min_firm_capital=int(s.firm_capital.min()),
            firm_capital_units=s.firm_capital.tolist(),
            household_cash_cents=sum(map(int,s.household_cash)),
            inventory_units_by_firm=s.inventory.tolist()))
        if t==500:
            with TemporaryDirectory() as tmp:
                path=Path(tmp)/"checkpoint.npz"
                checkpoint_save(path,c,s,sim.rng.bit_generator.state)
                cfg,loaded,rng=checkpoint_load(path)
                assert cfg.to_dict()==c.to_dict()
                probe=Simulation(cfg,state=loaded,rng_state=rng)
        elif 500<t<=520:
            assert probe.step().metrics==m
            assert probe.rng.bit_generator.state==sim.rng.bit_generator.state
            if t==520:
                with TemporaryDirectory() as tmp:
                    pa,pb=Path(tmp)/"a.npz",Path(tmp)/"b.npz"
                    checkpoint_save(pa,c,s,sim.rng.bit_generator.state)
                    checkpoint_save(pb,c,probe.state,probe.rng.bit_generator.state)
                    with np.load(pa,allow_pickle=False) as aa,np.load(pb,allow_pickle=False) as bb:
                        assert set(aa.files)==set(bb.files)
                        assert all(np.array_equal(aa[k],bb[k]) for k in aa.files)
                restart=True
                probe=None
    summary,windows=screen(rows)
    checkpoints={str(t):{k:rows[t-1].get(k,0) for k in FIELDS} for t in CHECKPOINTS}
    cap_fields=("capital_stock_units","capital_added_units","capital_depreciated_units",
        "capital_interfirm_purchases_cents","firm_cost_basis_earnings_cents","firm_book_equity_discrepancy_cents")
    capital_checkpoints={str(t):{k:rows[t-1][k] for k in cap_fields} for t in CHECKPOINTS}
    rng=digest(sim.rng.bit_generator.state)
    reference_match=None
    if arm==BASELINE:
        old=next(x for x in read_json(Path(f"docs/implementation/e8b-evidence/seed-{seed}.json"))
                 if x["arm"]=="fixed_zero")
        assert all(summary[k]==old[k] for k in ("first30","last30","ratios",
            "min_rolling30_after_warmup","survival_screen","rolling_employment_gate"))
        assert checkpoints==old["checkpoints"] and capital_checkpoints==old["capital_checkpoints"]
        assert rng==old["end_rng_sha256"]
        reference_match=True
    last=rows[-100:]
    extraction=sum(m["resource_extracted"] for m in last)
    ecological=resource_gate(final_stock=previous_stock,capacity=c.resource_capacity,
                             extraction_total=extraction)
    economic=summary["survival_screen"] and summary["rolling_employment_gate"] and restart
    added=sum(m["capital_added_units"] for m in rows)
    lost=sum(m["capital_depreciated_units"] for m in rows)
    assert initial_capital+added-lost==previous_capital
    min_late_firm=min(m["min_firm_capital"] for m in last)
    maintenance=capital_gate(final_capital=previous_capital,opening_late=opening_late,
        min_firm_capital=min_late_firm)
    d,p,e=ARMS[arm]
    summary.update(seed=seed,arm=arm,periods=PERIODS,depreciation_percent=d,
        investment_before_extras=bool(p),preserve_contributed_capital=bool(e),
        economic_pass=economic,resource_gate=ecological,capital_gate=maintenance,
        qualification_pass=economic and ecological and maintenance,
        nondepreciating_diagnostic=d==0,reference_match=reference_match,
        restart_verified=restart,zero_accounting_residuals=True,
        opening_sha256=fingerprint,end_rng_sha256=rng,
        total_money_cents=money,initial_capital_units=initial_capital,
        final_capital_units=previous_capital,capital_at_900=opening_late,
        min_late_firm_capital=min_late_firm,total_capital_added=added,total_capital_depreciated=lost,
        last100_added=mean(m["capital_added_units"] for m in last),
        last100_depreciated=mean(m["capital_depreciated_units"] for m in last),
        last100_resource_extracted=extraction/100,
        last100_resource_regenerated=mean(m["resource_regenerated"] for m in last),
        end_resource_stock=previous_stock,
        last100_firm_cash_share=mean(m["firm_cash_cents"]/money for m in last),
        last100_dividends=mean(m["dividends_cents"] for m in last),
        last100_consumption=mean(m["consumption_units"] for m in last),
        last100_stock_unmet=mean(m["unmet_stock_demand_units"] for m in last),
        total_interfirm_investment_cents=sum(m["capital_interfirm_purchases_cents"] for m in rows),
        checkpoints=checkpoints,capital_checkpoints=capital_checkpoints,
        cash_checkpoints={str(t):{k:rows[t-1][k] for k in ("firm_cash_cents",
            "household_cash_cents","dividends_cents","firm_capital_units",
            "inventory_units_by_firm","unmet_budget_demand_units","unmet_stock_demand_units")} for t in CHECKPOINTS})
    return dict(config=c.to_dict(),summary=summary,runtime=runtime(),metrics=rows,rolling30=windows)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--seed",type=int,choices=SEEDS,required=True)
    parser.add_argument("--arm",choices=ARMS,required=True)
    parser.add_argument("--output",type=Path,required=True)
    a=parser.parse_args()
    if a.output.exists():
        raise ValueError("require new output")
    result=run(a.seed,a.arm)
    atomic_json(a.output,result)
    print("E8C_RESULT "+canonical(result["summary"]).decode(),flush=True)

if __name__=="__main__":
    main()
