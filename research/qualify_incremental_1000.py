"""Frozen incremental-cash 1,000-period qualification, no parameter selection."""
import argparse
from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
from statistics import mean, pstdev
from tempfile import TemporaryDirectory

import numpy as np
from civitas.engine import Simulation
from civitas.experiments import atomic_json, digest, runtime
from civitas.model import Scenario
from civitas.persistence import checkpoint_load, checkpoint_save
from research.run_treasury_factorial import paired_initial, POLICY
from research.run_incremental_consumption import FIELDS, KEYS

SEEDS = (42,101,102,201,202,203)
POLICY_CASH = dict(version=2,income_bps=10000,wealth_bps=10000)
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--seed",type=int,choices=SEEDS,required=True)
    parser.add_argument("--output",type=Path,required=True)
    a=parser.parse_args()
    if a.output.exists():raise ValueError("require new output")
    base=replace(Scenario.from_file("scenarios/market.json"),seed=a.seed,steps=1000,treasury_distribution=POLICY)
    ref=paired_initial(base,Simulation(base),1.0,.02)
    c=replace(ref.scenario,initial_resource=base.initial_resource*100,
        resource_capacity=base.resource_capacity*100,budget_demand=POLICY_CASH)
    s=deepcopy(ref.state);s.resource=s.initial_resource=c.initial_resource
    s.prior_dividends_cents=np.zeros(len(s.household_cash),dtype=np.int64)
    sim=Simulation(c,state=s,rng_state=deepcopy(ref.rng.bit_generator.state))
    upper=int(base.population*max(q.productivity*q.resource_per_unit for q in base.sectors)*1.25)+len(s.firm_cash)
    assert c.initial_resource>upper*1000
    money=s.initial_total_money
    opening_digest=digest(dict(cash=s.household_cash.tolist(),firm_cash=s.firm_cash.tolist(),
        owners=[x.tolist() for x in s.firm_owner_households],skills=s.skills.tolist(),
        participation=s.participation.tolist(),resource=s.resource,rng=sim.rng.bit_generator.state))
    rows=[];restart_verified=False;probe=None
    prefix_rng=None
    for _ in range(1000):
        m=sim.step().metrics
        assert m["resource_stock"]>upper and m["total_money_cents"]==money
        assert all(v==0 for k,v in m.items() if "discrepancy" in k and v is not None)
        rows.append(dict(m,firm_cash_cents=sum(map(int,sim.state.firm_cash))))
        if len(rows)==240:prefix_rng=digest(sim.rng.bit_generator.state)
        if len(rows)==500:
            with TemporaryDirectory() as d:
                path=Path(d)/"checkpoint.npz"
                checkpoint_save(path,c,sim.state,sim.rng.bit_generator.state)
                config,loaded,rng=checkpoint_load(path)
                assert config.to_dict()==c.to_dict()
                probe=Simulation(config,state=loaded,rng_state=rng)
        elif 500<len(rows)<=520:
            pm=probe.step().metrics
            assert pm==m and probe.rng.bit_generator.state==sim.rng.bit_generator.state
            if len(rows)==520:
                # Compare complete serialized state, not just selected metrics.
                with TemporaryDirectory() as d:
                    pa,pb=Path(d)/"a.npz",Path(d)/"b.npz"
                    checkpoint_save(pa,c,sim.state,sim.rng.bit_generator.state)
                    checkpoint_save(pb,c,probe.state,probe.rng.bit_generator.state)
                    with np.load(pa,allow_pickle=False) as aa,np.load(pb,allow_pickle=False) as bb:
                        assert set(aa.files)==set(bb.files)
                        assert all(np.array_equal(aa[k],bb[k]) for k in aa.files)
                restart_verified=True;probe=None
    def avg(part):return {k:mean(m[k] for m in part) for k in KEYS}
    first,last=avg(rows[:30]),avg(rows[-30:])
    ratios={k:last[k]/first[k] if first[k] else None for k in KEYS}
    windows=[dict(start=i+1,end=i+30,**avg(rows[i:i+30])) for i in range(970+1)]
    # Screen frozen before execution. Additional rolling gate deliberately
    # excludes first 30 periods of initialization.
    min_roll={k:min(w[k] for w in windows if w["start"]>=31) for k in KEYS}
    survival=all(v is not None and v>=.8 for v in ratios.values()) and last["employment_rate"]>=.3
    rolling_gate=min_roll["employment_rate"]>=.3
    checkpoints={str(t):{k:rows[t-1].get(k,0) for k in FIELDS}
        for t in (1,12,30,60,120,180,240,300,400,500,600,700,800,900,1000)}
    prior= json.loads(Path("docs/implementation/incremental-consumption-results.json").read_text())
    prefix_match=None
    if a.seed in (42,101,102):
        old=next(x for x in prior["rows"] if x["seed"]==a.seed and x["arm"]=="incremental_cash")
        prefix_match=(avg(rows[:30])==old["first30"] and avg(rows[210:240])==old["last30"]
            and prefix_rng==old["end_rng_sha256"] and all(
                checkpoints[t][k]==v for t,metrics in old["checkpoints"].items() for k,v in metrics.items()))
        assert prefix_match
    late=rows[240:]
    summary=dict(seed=a.seed,periods=1000,first30=first,last30=last,ratios=ratios,
        survival_screen=survival,rolling_employment_gate=rolling_gate,
        qualification_pass=survival and rolling_gate and restart_verified,
        min_rolling30_after_warmup=min_roll,
        mean_after240=avg(late),std_after240={k:pstdev(m[k] for m in late) for k in KEYS},
        min_resource_stock=min(m["resource_stock"] for m in rows),
        total_extraction=sum(m["resource_extracted"] for m in rows),
        total_regeneration=sum(m["resource_regenerated"] for m in rows),
        min_household_cash_cents=min(m["household_monetary_assets_cents"] for m in rows),
        min_firm_cash_cents=min(m["firm_cash_cents"] for m in rows),
        min_price_mean_cents=min(m["quoted_price_mean_cents"] for m in rows),
        max_price_mean_cents=max(m["quoted_price_mean_cents"] for m in rows),
        end_price_mean_cents=rows[-1]["quoted_price_mean_cents"],
        full_employment_periods=sum(m["employment_rate"]==1 for m in rows),
        total_money_cents=money,zero_accounting_residuals=True,
        restart_verified=restart_verified,prefix_240_match=prefix_match,
        opening_sha256=opening_digest,end_rng_sha256=digest(sim.rng.bit_generator.state),
        checkpoints=checkpoints)
    print("QUAL1000_RESULT "+json.dumps(summary,sort_keys=True),flush=True)
    atomic_json(a.output,dict(config=c.to_dict(),summary=summary,runtime=runtime(),metrics=rows,
                              rolling30=windows))
if __name__=="__main__":main()
