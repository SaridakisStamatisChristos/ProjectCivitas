"""Generate a licensed synthetic example, or fit explicitly provided local data."""
from pathlib import Path
import argparse,csv,hashlib,json
from dataclasses import replace
from civitas.calibration import Target,OBSERVABLES,COLUMNS,predictions,run_calibration
from civitas.experiments import atomic_json
from civitas.model import Scenario

def synthetic_example(root:Path):
    root.mkdir(parents=True,exist_ok=True)
    base=Scenario(name="synthetic_calibration",population=160,steps=12,price_adjustment=0.02)
    truth=replace(base,automation_base=0.25,labor_participation=0.8)
    plan=dict(schema_version=1,base=base.to_dict(),parameters={"automation_base":[0.0,0.25,0.5],
        "labor_participation":[0.5,0.8,1.0]},train_seeds=[11,12,13],holdout_seeds=[101,102,103],tie_tolerance=1e-12)
    atomic_json(root/"plan.json",plan)
    targets=[]
    for split,seeds,steps in (("train",plan["train_seeds"],(3,6,9)),("holdout",plan["holdout_seeds"],(10,12))):
        template=tuple(Target(split,step,metric,OBSERVABLES[metric],0.0,scale,1.0)
                       for step in steps for metric,scale in (("production_units",40.0),("labor_participation_rate",0.1),("consumption_units",20.0)))
        pred=predictions(truth,seeds,template)
        targets.extend(dict(split=t.split,step=t.step,metric=t.metric,unit=t.unit,value=pred[t.key]["mean"],
                            scale=t.scale,weight=t.weight) for t in template)
    path=root/"observations.csv"
    with path.open("w",encoding="utf-8",newline="") as stream:
        writer=csv.DictWriter(stream,fieldnames=COLUMNS,lineterminator="\n");writer.writeheader();writer.writerows(targets)
    meta=dict(schema_version=1,title="Synthetic CIVITAS parameter recovery",
              source="Generated locally by research.run_calibration using the same CIVITAS simulator; true scenario and seeds in generator.json",
              license="CC0-1.0",synthetic=True,time_basis="abstract_model_period",
              mapping="Identity mapping from raw model observations averaged across declared independent train/holdout seed sets.",
              csv_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    atomic_json(root/"dataset.json",meta)
    atomic_json(root/"generator.json",dict(truth=truth.to_dict(),train_seeds=plan["train_seeds"],holdout_seeds=plan["holdout_seeds"],
                caveat="Deliberate same-model synthetic identification; not real observations."))
    report=run_calibration(root/"plan.json",path,root/"dataset.json",root/"report.json")
    if report["selected_parameters"]!={"automation_base":0.25,"labor_participation":0.8} or report["training_loss"]!=0 or report["holdout"].get("loss")!=0:
        raise AssertionError("synthetic reference recovery differs")
    if report["failed_candidates"] or len(report["near_optimal_parameters"])!=1:raise AssertionError("synthetic grid qualification incomplete")
    return report

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--plan",type=Path);p.add_argument("--observations",type=Path);p.add_argument("--metadata",type=Path)
    a=p.parse_args()
    if any(x is not None for x in (a.plan,a.observations,a.metadata)):
        if not all(x is not None for x in (a.plan,a.observations,a.metadata)):p.error("all three input paths required")
        report=run_calibration(a.plan,a.observations,a.metadata,a.output/"report.json")
    else:report=synthetic_example(a.output)
    summary={k:report[k] for k in ("candidate_count","failed_candidates","selected_parameters","training_loss","identifiability","validation_scope","plan_sha256","runtime")}
    summary["holdout_loss"]=report["holdout"].get("loss")
    summary["holdout_status"]=report["holdout"]["status"];summary["dataset_sha256"]=report["dataset"]["csv_sha256"]
    summary["training_observations"]=len(next(c["training"] for c in report["candidates"] if c["parameters"]==report["selected_parameters"]))
    summary["holdout_observations"]=len(report["holdout"].get("observations",[]))
    atomic_json(a.output/"summary.json",summary)
    print("CALIBRATION_SUMMARY "+json.dumps(summary,allow_nan=False),flush=True)

if __name__=="__main__":main()
