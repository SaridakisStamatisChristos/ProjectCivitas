"""End-to-end installed SDK, Genesis, exact resume, audit, exports and real figures."""
import argparse,json
from pathlib import Path
from civitas import sdk,__version__
from civitas.society_genesis import default_society_plan
from civitas.world_genesis import write_world,verify_world
from civitas.persistence import checkpoint_load
from civitas.experiments import atomic_json
from civitas.visualization import from_runs,render

def main():
    p=argparse.ArgumentParser();p.add_argument("--output",type=Path,required=True);root=p.parse_args().output
    root.mkdir(parents=True,exist_ok=True)
    plan=default_society_plan(mode="configured",population=48,seed=101)
    world=root/"world";write_world(world,plan);verify_world(world)
    c,_,_=checkpoint_load(world/"initial_checkpoint.npz")
    full,first,second=(root/x for x in ("full","first","second"))
    sdk.resume(world/"initial_checkpoint.npz",full,steps=12);sdk.resume(world/"initial_checkpoint.npz",first,steps=5);sdk.resume(first/"checkpoint.npz",second,steps=7)
    for path in (full,first,second):assert sdk.audit_run(path)["exact_replay"]
    records=sdk.inspect_run(full)["observations"]
    assert records==sdk.inspect_run(first)["observations"]+sdk.inspect_run(second)["observations"]
    assert sdk._checkpoint_content(full/"checkpoint.npz")==sdk._checkpoint_content(second/"checkpoint.npz")
    assert any(r["cross_region_trade_cents"]>0 for r in records)
    assert sum(r["cross_region_migrants"] for r in records)>0
    assert sum(r["research_successes"] for r in records)>0 and sum(r["technology_adoptions_completed"] for r in records)>0
    report=sdk.observatory([full],root/"observatory")
    sdk.export_run(full,root/"trajectory.csv")
    render(from_runs([full],"population_by_region:0"),root/"region.svg")
    atomic_json(root/"qualification.json",dict(status="PASS",version=__version__,periods=12,split=[5,7],exact_final_state=True,observatory_files=report["files"],limitation="Synthetic software qualification only."))
    print((root/"qualification.json").read_text(encoding="utf-8"))
if __name__=="__main__":main()
