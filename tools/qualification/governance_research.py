"""Source-bound H5 controlled institutional comparison; no empirical rankings."""
import argparse,json
from pathlib import Path
from civitas.experiments import run_suite,verify_suite,read_json,unseal,atomic_json,paired
from civitas.visualization import from_suite,render,export_data

ECONOMIC=("production_units","employment_rate","disposable_income_gini","mean_household_disposable_income_cents","government_balance_cents","government_tax_revenue_cents","organization_worker_surplus_cents","resource_stock","household_cash_share","firm_cash_share")
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args();root=args.output;root.mkdir(parents=True,exist_ok=True)
    plan=read_json(Path("research/governance-plan.json"))
    suite=root/"suite";summary=run_suite(suite,plan)
    assert summary==verify_suite(suite)
    records={};periods=0;tax_total=0;worker_total=0
    for path in sorted((suite/"cells").glob("*.json")):
        rec=unseal(read_json(path));rows=rec["periods"];c=rec["cell"]["scenario"];g=c["governance"]
        method=g["proposals"][0]["voting"]["method"];form=g["organizations"]["initial"][0]["contract"]["form"];enact=g["enactment"]
        key=(form,enact,method,rec["cell"]["seed"]);assert key not in records;records[key]=rows
        rate={"plurality":1000,"runoff":3000,"proportional":0}[method] if enact else 0
        for row in rows:
            step=row["step"];wages=row["household_gross_wages_cents"];tax=row["government_tax_revenue_cents"]
            expected=rate if step>=3 else 0
            assert row["government_balance_cents"]>=0 and 0<=tax<=wages
            assert 0<=wages*expected//10000-tax<=row["households"]
            assert row["institution_votes"]==(12 if step==2 else 0)
            assert row["institution_eligible"]==(40 if step==2 else 0)
            assert row["institution_abstentions"]==(28 if step==2 else 0)
            if enact:
                assert row["institution_policies_enacted"]==int(step==3 and rate!=0)
            if form=="investor":assert row["organization_worker_surplus_cents"]==0
            tax_total+=tax;worker_total+=row["organization_worker_surplus_cents"];periods+=1
    assert len(records)==36 and periods==36*48 and tax_total>0 and worker_total>0
    negative_controls=0
    for form in ("investor","cooperative"):
        for seed in plan["seeds"]:
            control=records[form,False,"plurality",seed]
            for enact,method in ((False,"runoff"),(False,"proportional"),(True,"proportional")):
                comparison=records[form,enact,method,seed]
                assert all(all(a[k]==b[k] for k in ECONOMIC) for a,b in zip(control,comparison,strict=True))
                negative_controls+=len(control)
            for method in ("plurality","runoff"):
                treatment=records[form,True,method,seed]
                assert all(all(a[k]==b[k] for k in ECONOMIC) for a,b in zip(control[:2],treatment[:2],strict=True))
    effects={}
    for form in ("investor","cooperative"):
        for method in ("plurality","runoff","proportional"):
            effects[form+":"+method]={m:paired({seed:records[form,False,method,seed][-1][m] for seed in plan["seeds"]},{seed:records[form,True,method,seed][-1][m] for seed in plan["seeds"]}) for m in plan["metrics"]}
    atomic_json(root/"qualification.json",dict(status="PASS",cells=len(records),periods=periods,matching=summary["matching"],negative_control_period_pairs=negative_controls,total_tax_cents=tax_total,total_worker_surplus_cents=worker_total,paired_enactment_effects=effects,limitations="Fixed synthetic ballots and one designated private firm; 3 seeds; not empirical inference or institutional rankings. Legal titles and initial physical and monetary states matched. Endogenous RNG may diverge."))
    for metric in ("production_units","employment_rate","disposable_income_gini","government_balance_cents","government_tax_revenue_cents","organization_worker_surplus_cents","institution_votes"):
        report=from_suite(suite,metric);render(report,root/(metric+".svg"));export_data(report,root/(metric+".json"))
    q=read_json(root/"qualification.json")
    print(json.dumps({k:v for k,v in q.items() if k!="paired_enactment_effects"},sort_keys=True))
if __name__=="__main__":main()
