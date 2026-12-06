"""I5 source-bound factorial: six factors, conditional matched initial states."""
import argparse,hashlib,json,statistics,itertools
from pathlib import Path
from civitas.experiments import run_suite,verify_suite,read_json,unseal,atomic_json,estimate
from civitas.visualization import render,export_data,metric_unit
from civitas.model import Scenario

FACTORS=("innovation","diffusion","ownership","reinvestment","automation","training")
METRICS=("production_units","consumption_units","technology_total_employment_rate","technology_disposable_income_gini","technology_total_labor_income_cents","technology_disposable_income_total_cents","capital_stock_units","resource_stock","resource_intensity","technology_deployed_output_units")
def factor_key(c):
    t=c["technology"]
    return (int(bool(t["research"]["projects"])),int(t["adoption"]["mode"]=="open"),int(c["ownership_fraction"]>.1),int(c["capital_investment_budget_share"]>0),int(c["automation_base"]>0),int(t["adoption"]["requests"][0]["skill_gain_bps"]>0))
def average(values):
    return None if any(v is None for v in values) else statistics.mean(values)
def observation(rows,metric,period=None):
    if metric=="resource_intensity":
        selected=rows if period is None else [rows[period]]
        output=sum(r["production_units"] for r in selected)
        return sum(r["resource_extracted"]+r["research_resource_units"] for r in selected)/output if output else None
    return rows[-1 if period is None else period][metric]
def marginal(records,seeds,metric,indices,values,period=None):
    return {seed:average([observation(rows,metric,period) for (key,s),rows in records.items() if s==seed and all(key[i]==v for i,v in zip(indices,values))]) for seed in seeds}
def differences(a,b):
    return [None if a[k] is None or b[k] is None else b[k]-a[k] for k in sorted(a)]
def interaction(records,seeds,metric,a,b):
    groups={v:marginal(records,seeds,metric,(a,b),v) for v in itertools.product((0,1),repeat=2)}
    values=[]
    for seed in seeds:
        z=[groups[v][seed] for v in ((0,0),(0,1),(1,0),(1,1))]
        values.append(None if any(v is None for v in z) else z[3]-z[2]-z[1]+z[0])
    return estimate(values)

def plot_marginal(root,records,seeds,metric,a,b,unit,periods):
    labels={"innovation":("exogenous","funded R&D"),"diffusion":("disabled","open"),"ownership":("concentrated","broad"),"reinvestment":("none","20% budget"),"automation":("baseline","+25%"),"training":("no skill gain","+50% skill")}
    series=[]
    for v in itertools.product((0,1),repeat=2):
        points=[]
        for period in range(periods):
            result=estimate(list(marginal(records,seeds,metric,(a,b),v,period).values()))
            interval=result.pop("approximate_mc95")
            points.append(dict(step=period+1,**result,mc95_low=interval[0] if interval else None,mc95_high=interval[1] if interval else None))
        name=labels[FACTORS[a]][v[0]]+" / "+labels[FACTORS[b]][v[1]]
        series.append(dict(id=str(v),label=name,points=points))
    report=dict(metric=metric,unit=unit,series=series,limitation="Within-seed marginal averages across other factorial treatments; bands reflect three seeds, not empirical uncertainty.")
    name=FACTORS[a]+"-"+FACTORS[b]+"-"+metric
    render(report,root/(name+".svg"));export_data(report,root/(name+".json"))

def main():
    parser=argparse.ArgumentParser();parser.add_argument("--output",type=Path,required=True)
    root=parser.parse_args().output;root.mkdir(parents=True,exist_ok=True)
    plan=read_json(Path("research/technology-plan.json"));seeds=plan["seeds"]
    suite=root/"suite";summary=run_suite(suite,plan)
    assert summary==verify_suite(suite)
    records={};fingerprints={};rngs={};end_rngs={};counts=dict(successes=0,failures=0,adoptions=0,deployed_output=0,resource=0,research_cents=0)
    example=None
    for path in sorted((suite/"cells").glob("*.json")):
        rec=unseal(read_json(path));rows=rec["periods"];c=rec["cell"]["scenario"];seed=rec["cell"]["seed"];key=factor_key(c);example=c
        assert (key,seed) not in records;records[key,seed]=rows
        fingerprints.setdefault((seed,key[2]),set()).add(rec["initial_state_sha256"])
        rngs.setdefault(seed,set()).add(rec["initial_rng_sha256"])
        end_rngs.setdefault(seed,set()).add(rec["end_rng_sha256"])
        success=int(hashlib.sha256(f"civitas-research-v1:{seed}:discover:0".encode("ascii")).hexdigest(),16)*2 < (1<<256)
        discovered=not key[0] or success
        for r in rows:
            step=r["step"]
            assert r["technology_known"]==int(discovered)
            assert r["research_successes"]==int(key[0] and success and step==1)
            assert r["research_failures"]==int(key[0] and not success and step==1)
            assert r["research_spending_cents"]==(200 if key[0] and step==1 else 0)
            assert r["research_resource_units"]==(3 if key[0] and step==1 else 0)
            if not key[1] or not discovered:
                assert r["technology_deployed_firms"]==0 and r["technology_adoptions_started"]==0
            if step<4:assert r["technology_deployed_output_units"]==0
            assert 0<=r["technology_deployed_output_units"]<=r["production_units"]
            assert r["technology_total_employed"]<=r["labor_force"]
            counts["successes"]+=r["research_successes"];counts["failures"]+=r["research_failures"]
            counts["adoptions"]+=r["technology_adoptions_completed"];counts["deployed_output"]+=r["technology_deployed_output_units"]
            counts["resource"]+=r["resource_extracted"]+r["research_resource_units"];counts["research_cents"]+=r["research_spending_cents"]
    assert set(records)==set(itertools.product(itertools.product((0,1),repeat=6),seeds))
    assert len(fingerprints)==6 and all(len(v)==1 for v in fingerprints.values()) and all(len(v)==1 for v in rngs.values())
    assert all(v>0 for v in counts.values())
    # Training cannot affect economics when diffusion is disabled.
    controls=0
    for (key,seed),rows in records.items():
        if key[1]==0 and key[5]==0:
            other=records[(*key[:5],1),seed]
            assert rows==other
            controls+=len(rows)
    effects={};interactions={}
    for i,name in enumerate(FACTORS):
        effects[name]={m:estimate(differences(marginal(records,seeds,m,(i,),(0,)),marginal(records,seeds,m,(i,),(1,)))) for m in METRICS}
    for a,b in itertools.combinations(range(6),2):
        interactions[FACTORS[a]+":"+FACTORS[b]]={m:interaction(records,seeds,m,a,b) for m in METRICS}
    result=dict(status="PASS",cells=len(records),periods=sum(map(len,records.values())),matched_initial_strata=len(fingerprints),matched_initial_rng_seeds=sum(len(x)==1 for x in rngs.values()),matched_end_rng_seeds=sum(len(x)==1 for x in end_rngs.values()),negative_control_period_pairs=controls,counts=counts,main_effects=effects,two_factor_interactions=interactions,limitations="Six binary factors, three fixed seeds, short horizon, synthetic model. Conditional matching within ownership strata; ownership intentionally changes title distribution. Marginal effects average all remaining settings equally; normal Monte Carlo intervals reflect seed variation only. Resource intensity includes research extraction and uses horizon totals for contrasts. No empirical forecasts or institutional rankings.")
    atomic_json(root/"qualification.json",result)
    for a,b,m in ((0,1,"production_units"),(0,1,"resource_intensity"),(2,3,"technology_disposable_income_gini"),(4,5,"technology_total_employment_rate")):
        unit="primary resource quanta per output bundle (including R&D)" if m=="resource_intensity" else metric_unit(Scenario.from_dict(example),m)
        plot_marginal(root,records,seeds,m,a,b,unit,24)
    print(json.dumps({k:v for k,v in result.items() if k not in ("main_effects","two_factor_interactions")},sort_keys=True))
if __name__=="__main__":main()
