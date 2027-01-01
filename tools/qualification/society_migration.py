"""Migrate actual v0.3 development checkpoints, formats 14–17, from pinned source."""
from pathlib import Path
import argparse,json,os,subprocess,sys,tempfile
import numpy as np
PROBE=r"""
import json,sys
from pathlib import Path
from civitas.engine import Simulation
from civitas.model import Scenario
from civitas.persistence import checkpoint_load,checkpoint_save
from civitas.society_genesis import default_society_plan
from civitas.world_genesis import resolve_plan
mode,root=sys.argv[1:];root=Path(root);rows={}
for fmt in range(14,18):
    path=root/f"{fmt}.npz"
    if mode=="old":
        raw=resolve_plan(default_society_plan(mode="configured",population=24,seed=101)).to_dict()
        raw.pop("world_genesis")
        for field,needed in (("governance",15),("technology",16),("social",17)):
            if fmt<needed:raw.pop(field,None)
        sim=Simulation(Scenario.from_dict(raw));sim.run(3)
        checkpoint_save(path,sim.scenario,sim.state,sim.rng.bit_generator.state)
    else:
        c,state,rng=checkpoint_load(path);sim=Simulation(c,state=state,rng_state=rng)
    rows[fmt]=[p.metrics for p in sim.run(4)]
    checkpoint_save(root/f"{fmt}-{mode}.npz",sim.scenario,sim.state,sim.rng.bit_generator.state)
print(json.dumps(rows,sort_keys=True,allow_nan=False))
"""
def probe(source,mode,root):
    env=dict(os.environ,PYTHONPATH=str(source/"src"))
    p=subprocess.run([sys.executable,"-c",PROBE,mode,str(root)],cwd=source,env=env,capture_output=True,text=True,encoding="utf-8")
    if p.returncode:raise RuntimeError(p.stderr)
    return json.loads(p.stdout)

def main():
    parser=argparse.ArgumentParser();parser.add_argument("--previous",type=Path,required=True);parser.add_argument("--output",type=Path,required=True);parser.add_argument("--version",default="0.3.0.dev0",help="version the previous source must report");args=parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp);previous=probe(args.previous.resolve(),"old",root)
        candidate=probe(Path(__file__).resolve().parents[2],"new",root)
        assert previous==candidate,"society migration trajectory differs"
        cases=[]
        for fmt in range(14,18):
            with np.load(root/f"{fmt}.npz",allow_pickle=False) as old:
                assert int(old["checkpoint_version"])==fmt and str(old["software_version"])==args.version
            with np.load(root/f"{fmt}-old.npz",allow_pickle=False) as a,np.load(root/f"{fmt}-new.npz",allow_pickle=False) as b:
                assert set(a.files)==set(b.files)
                for field in a.files:
                    if field!="software_version":assert np.array_equal(a[field],b[field]),(fmt,field)
                cases.append(dict(format=fmt,periods=4,matched_state_members=len(a.files)-1))
    result=dict(status="PASS",previous_version=args.version,cases=cases)
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8");print(result)
if __name__=="__main__":main()
