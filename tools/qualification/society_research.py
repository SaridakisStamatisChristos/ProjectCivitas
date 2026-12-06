"""Matched policy/peer/exchange experiment with a zero-edge negative control."""
import argparse,json
from copy import deepcopy
from pathlib import Path
from civitas.society_genesis import default_society_plan
from civitas.world_genesis import resolve_plan
from civitas.experiments import run_suite,verify_suite,compile_plan,read_json,unseal,atomic_json,paired
from civitas import sdk,visualization as viz
from civitas.model import Scenario

def plan():
    c=resolve_plan(default_society_plan(mode="configured",population=32,seed=101)).to_dict()
    c.pop("world_genesis");c["steps"]=12;c["name"]="society observatory factorial"
    social=[]
    for topology in ("empty","seeded_ring"):
        for sharing in ("none","peer_quotes"):
            social.append(dict(c["social"],topology=topology,initial_neighbors=int(topology!="empty"),sharing=sharing,events=[]))
    governance=[deepcopy(c["governance"]) for _ in range(2)]
    for g,tax in zip(governance,(0,2000)):g["proposals"][0]["options"]["change"]["value"]=tax
    routes={k:[[0,1],[1,0]] for k in ("trade","migration","knowledge")}
    exchange=[dict(version=1,routes=deepcopy(routes),shocks=[]) for _ in range(2)]
    exchange[1]["shocks"]=[dict(id="embargo",channel="trade",origin=0,destination=1,start=3,end=8,allowed=False)]
    metrics=["production_units","consumption_units","employment_rate","disposable_income_gini","cross_region_trade_cents","social_peer_quotes","resource_stock"]
    return dict(schema_version=1,base=c,seeds=[101,202,303],factors=dict(social=social,governance=governance,societies=exchange),metrics=metrics)

def key(c):
    return (c["social"]["topology"],c["social"]["sharing"],c["governance"]["proposals"][0]["options"]["change"]["value"],bool(c["societies"]["shocks"]))

def main():
    parser=argparse.ArgumentParser();parser.add_argument("--output",type=Path,required=True);root=parser.parse_args().output
    root.mkdir(parents=True,exist_ok=True);p=plan();atomic_json(root/"plan.json",p)
    suite=root/"suite";summary=run_suite(suite,p);assert verify_suite(suite)==summary
    records={};initial={}
    for file in sorted((suite/"cells").glob("*.json")):
        r=unseal(read_json(file));k=key(r["cell"]["scenario"]);seed=r["cell"]["seed"];records[k,seed]=r
        initial.setdefault((k[0],seed),set()).add((r["initial_state_sha256"],r["initial_rng_sha256"]))
    assert len(records)==48 and len(initial)==6 and all(len(v)==1 for v in initial.values())
    negatives=0
    for (k,seed),r in records.items():
        if k[0]=="empty" and k[1]=="none":
            other=records[(k[0],"peer_quotes",k[2],k[3]),seed]
            assert r["periods"]==other["periods"]
            negatives+=len(r["periods"])
        if k[1]=="none" or k[0]=="empty":assert all(row["social_peer_quotes"]==0 for row in r["periods"])
    effects={}
    for tax in (0,2000):
        for shock in (False,True):
            for m in p["metrics"]:
                a={seed:records[("seeded_ring","none",tax,shock),seed]["periods"][-1][m] for seed in p["seeds"]}
                b={seed:records[("seeded_ring","peer_quotes",tax,shock),seed]["periods"][-1][m] for seed in p["seeds"]}
                effects[f"{tax}:{shock}:{m}"]=paired(a,b)
    # Representative complete histories, including independently replayed checkpoints.
    runs=[]
    for sharing in ("none","peer_quotes"):
        r=records[("seeded_ring",sharing,2000,True),101]
        c=Scenario.from_dict(r["cell"]["scenario"]);dest=root/("run-"+sharing);sdk.run(c,dest)
        assert sdk.audit_run(dest)["exact_replay"];assert sdk.inspect_run(dest)["observations"]==r["periods"]
        runs.append(dest)
    sdk.observatory(runs,root/"observatory")
    out=dict(status="PASS",cells=len(records),periods=sum(len(r["periods"]) for r in records.values()),matched_initial_strata=len(initial),negative_control_period_pairs=negatives,peer_effects=effects,representative_replays=2,limitations="Three fixed seeds. Matched initial state within topology. Peer effects are modeled contrasts at fixed tax/embargo settings, not empirical causal claims; no normative ranking.")
    atomic_json(root/"qualification.json",out)
    print(json.dumps({k:v for k,v in out.items() if k!="peer_effects"},sort_keys=True))
if __name__=="__main__":main()
