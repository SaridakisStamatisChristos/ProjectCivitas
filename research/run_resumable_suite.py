"""E3 executable resume qualification using an editable experiment plan."""
from pathlib import Path
import argparse,json,subprocess
from civitas.experiments import read_json,run_suite,verify_suite,digest

def run(root):
    plan=read_json(Path("scenarios/experiments/behavior_grid.json"))
    a=root/"resumed";b=root/"uninterrupted"
    partial=run_suite(a,plan,max_new_cells=5)
    assert partial["completed"]==5
    first=run_suite(a,plan);second=run_suite(b,plan)
    assert first==second==verify_suite(a)
    assert {p.name:p.read_bytes() for p in (a/"cells").glob("*.json")}=={p.name:p.read_bytes() for p in (b/"cells").glob("*.json")}
    result=dict(source_sha=subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip(),
                partial_cells=5,simulations_per_suite=first["simulations"],periods_per_suite=first["periods"],
                exact_equal_shards=True,summary_sha256=digest(first),experiment_id=first["experiment_id"])
    print(json.dumps(result,indent=2))
    (root/"qualification.json").write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8")
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--output",type=Path,required=True)
    run(p.parse_args().output)
