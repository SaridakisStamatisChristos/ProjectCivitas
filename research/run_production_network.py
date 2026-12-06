"""Matched, source-bound network research; all figures are synthetic."""
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import argparse
import json
import statistics
import subprocess
import numpy as np
from civitas.model import Scenario
from civitas.engine import Simulation
from civitas.finance import CreditFlows,originate
from civitas.balance_sheet import capture_book_snapshot
from civitas.persistence import config_digest,checkpoint_save,checkpoint_load
from civitas.commodities import CommodityCatalog

ROOT=Path(__file__).resolve().parents[1]
ARMS=("jit","buffered","bottleneck","failure")
KEYS=("money_discrepancy_cents","resource_discrepancy_units","goods_discrepancy_units","capital_discrepancy_units",
      "firm_cashflow_discrepancy_cents","household_cashflow_discrepancy_cents","loan_discrepancy_cents","firm_book_equity_discrepancy_cents")

def configuration(seed,arm,population=1000,periods=24):
    c=Scenario.from_file(ROOT/"scenarios/production_network.json")
    raw=deepcopy(c.production_network)
    if arm=="jit":del raw["logistics"]
    if arm=="bottleneck":raw["environment"]["resources"][0]["flow_limit"]=10
    return replace(c,seed=seed,population=population,steps=periods,production_network=raw)

def engineered_failure(sim):
    """External opening balance-sheet stress; no monetary or physical issuance."""
    s=sim.state;c=sim.scenario
    buyers=sorted({x["buyer"] for x in s.logistics.shipments if x["arrival_step"]>s.step})
    if not buyers:raise AssertionError("failure fixture has no pending shipment")
    f=buyers[0];peer=next(i for i in range(len(s.firm_cash)) if i!=f and s.firm_active[i])
    old_id=s.firm_registry.active_id(f)
    cash=s.total_money()
    before=CommodityCatalog.from_dict(c.commodity_catalog).snapshot(s,c.firms_per_sector)
    pending=[deepcopy(x) for x in s.logistics.shipments if x["buyer"]==f]
    assets=capture_book_snapshot(s,c).firm_equity[f]+int(s.firm_loan_liabilities_cents[f])
    principal=max(10000,assets*3+1000)
    if principal>c.credit_max_principal_per_firm_cents:raise AssertionError("fixture exceeds credit limit")
    s.transaction_events=[];s.journal={}
    remaining=principal
    for h,v in enumerate(s.household_cash):
        n=min(remaining,int(v))
        if n:s.transfer("household",h,"savings",h,n,"savings_deposit");remaining-=n
        if not remaining:break
    if remaining:raise AssertionError("fixture lacks genuine savings")
    originate(s,f,principal,s.household_savings.copy(),CreditFlows.empty(s))
    s.transfer("firm",f,"firm",peer,int(s.firm_cash[f]),"engineered_cash_reallocation")
    s.validate_dimensions(c);s.validate()
    after=CommodityCatalog.from_dict(c.commodity_catalog).snapshot(s,c.firms_per_sector)
    assert before==after and cash==s.total_money()
    return dict(step=s.step,firm=f,legal_id=old_id,principal=principal,pending_at_shock=pending,
                transfers=deepcopy(s.transaction_events),money_before=cash,money_after=s.total_money())

def run(seed,arm,population=1000,periods=24):
    c=configuration(seed,arm,population,periods);sim=Simulation(c)
    rows=[];shock=None
    for i in range(periods):
        if i==2 and arm=="failure":shock=engineered_failure(sim)
        p=sim.step()
        if any(p.metrics[k]!=0 for k in KEYS) or any(p.metrics["commodity_discrepancies"].values()) or any(p.metrics["environment_discrepancies"].values()):
            raise AssertionError(f"discrepancy {seed}/{arm}/{i}")
        rows.append(dict(metrics=p.metrics,physical=p.physical_transactions,transactions=p.transactions,
                         noncash=p.noncash_transactions,lifecycle=p.lifecycle_transactions,identity=p.firm_identity_transactions))
    if shock is not None:
        assert sim.state.firm_registry.records[shock["legal_id"]].closed_step is not None
        assert any(e["kind"]=="shipment_disposal" for row in rows for e in row["physical"])
    return dict(seed=seed,arm=arm,scenario=c.to_dict(),config_sha256=config_digest(c),shock=shock,periods=rows,
        final_output=sum(r["metrics"]["production_by_sector"]["final"] for r in rows),
        intermediate_cash=sum(r["metrics"]["intermediate_purchases_cents"] for r in rows),
        defaults=sum(r["metrics"]["loan_defaults_cents"] for r in rows),
        closures=sum(r["metrics"]["firm_liquidations"] for r in rows),
        disposals=sum(e["kind"]=="shipment_disposal" for r in rows for e in r["physical"]),
        physical_events=sum(len(r["physical"]) for r in rows),cash_events=sum(len(r["transactions"]) for r in rows))

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--seeds",type=int,default=4)
    parser.add_argument("--population",type=int,default=1000)
    parser.add_argument("--periods",type=int,default=24)
    args=parser.parse_args()
    if args.seeds<1 or args.periods<5 or args.population<100:parser.error("invalid research workload")
    args.output.mkdir(parents=True,exist_ok=True)
    cases=[run(seed,arm,args.population,args.periods) for seed in range(1,args.seeds+1) for arm in ARMS]
    raw=(json.dumps(cases,sort_keys=True,separators=(",",":"),allow_nan=False)+"\n").encode()
    (args.output/"cases.json").write_bytes(raw)
    by_arm={arm:{k:sum(r[k] for r in cases if r["arm"]==arm) for k in
                ("final_output","intermediate_cash","defaults","closures","disposals","physical_events","cash_events")} for arm in ARMS}
    summary=dict(source_sha=subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip(),
                 seeds=args.seeds,population=args.population,simulations=len(cases),audited_periods=len(cases)*args.periods,
                 accounting_discrepancies=0,case_sha256=sha256(raw).hexdigest(),arms=by_arm,
                 paired_mean_final_output_delta_vs_buffered={arm:statistics.mean(
                    next(r["final_output"] for r in cases if r["seed"]==seed and r["arm"]==arm)-
                    next(r["final_output"] for r in cases if r["seed"]==seed and r["arm"]=="buffered")
                    for seed in range(1,args.seeds+1)) for arm in ARMS if arm!="buffered"},
                 caveat="Synthetic network stress, not empirical calibration; no input substitution modeled.")
    (args.output/"summary.json").write_text(json.dumps(summary,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(summary,indent=2))

if __name__=="__main__":main()
