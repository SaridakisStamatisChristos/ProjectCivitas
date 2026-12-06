"""Run source-bound G5 factorial research and independently check roll-forward."""
import argparse
import json
from pathlib import Path
from civitas.experiments import run_suite,verify_suite,read_json,unseal,atomic_json
from civitas.visualization import from_suite,render,export_data

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args();root=args.output;root.mkdir(parents=True,exist_ok=True)
    plan=read_json(Path("research/demography-plan.json"))
    suite=root/"suite";summary=run_suite(suite,plan)
    assert summary==verify_suite(suite)
    periods=0;totals={"births":0,"deaths":0,"people_moved":0,"training_sessions":0,"estate_distributions_cents":0}
    for path in sorted((suite/"cells").glob("*.json")):
        record=unseal(read_json(path));rows=record["periods"];c=record["cell"]["scenario"];population=c["population"]
        for row in rows:
            population+=row["demography_births"]-row["demography_deaths"]
            assert row["population"]==population
            assert sum(row["population_by_region"].values())==population
            assert row["demography_children"]+row["demography_working_age"]+row["demography_older"]==population
            assert all(row["population_by_region"][str(i)]<=cap for i,cap in enumerate(c["geography"]["capacities"]))
            assert row["housing_occupied"]<=min(row["households"],sum(c["public_services"]["housing"]["slots"]))
            assert row["public_service_sessions"]["health"]<=sum(c["public_services"]["services"][0]["capacity"])
            totals["births"]+=row["demography_births"];totals["deaths"]+=row["demography_deaths"];totals["people_moved"]+=row["migration_people"];totals["training_sessions"]+=row["education_completed"];totals["estate_distributions_cents"]+=row["demography_estate_distributions_cents"];periods+=1
    assert periods==24*72 and totals["births"]>0 and totals["deaths"]>0 and totals["people_moved"]>0 and totals["training_sessions"]>0
    atomic_json(root/"qualification.json",dict(status="PASS",cells=summary["simulations"],periods=periods,matching=summary["matching"],totals=totals,limitations="Synthetic seed-paired controls; different population and education pathways may diverge RNG streams. No empirical forecasts."))
    for metric in ("population","demography_older","mean_living_skill","cohort_skill_mean:adult","population_by_region:0","housing_occupied","employment_rate"):
        report=from_suite(suite,metric);name=metric.replace(":","-")
        render(report,root/(name+".svg"));export_data(report,root/(name+".json"))
    print(json.dumps(read_json(root/"qualification.json"),sort_keys=True))
if __name__=="__main__":main()
