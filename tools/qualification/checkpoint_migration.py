"""Execute actual development-source checkpoints through the candidate loader.

Run both worktrees with the same Python/NumPy runtime. No relabelled fixtures.
"""
from pathlib import Path
import argparse
import json
import os
import subprocess
import sys
import tempfile
import numpy as np

PROBE = r"""
import json, sys
from pathlib import Path
from dataclasses import replace
from civitas.engine import Simulation
from civitas.model import Scenario
from civitas.persistence import checkpoint_load, checkpoint_save
from test_firm_lifecycle import scenario as lifecycle, bankrupt
from test_legal_firm_identity import legal
from test_financial_intermediation import small_credit
from test_cost_basis_accounting import toy
from test_production_network import scenario as network
from test_network_logistics import buffered
from test_environment import environmental
from test_interest_credit import world, fund
from test_banking import bank_world, advance
from test_fiscal import config as fiscal_config
mode, root = sys.argv[1:]
root=Path(root)
rows={}
for fmt in range(3,14):
    path=root/f"{fmt}.npz"
    if mode=="old":
        if fmt==3:s=Simulation(Scenario(name="migration",population=20,transaction_trace=True))
        elif fmt==4:s=Simulation(toy())
        elif fmt==5:s=Simulation(small_credit())
        elif fmt==6:s=Simulation(lifecycle());bankrupt(s)
        elif fmt==7:s=Simulation(legal());bankrupt(s)
        elif fmt==8:s=Simulation(network())
        elif fmt==9:s=Simulation(buffered())
        elif fmt==10:s=Simulation(environmental())
        elif fmt==11:s=world();fund(s,100)
        elif fmt==12:s=bank_world(deposit_share_bps=1000);s.step();advance(s)
        else:
            c=replace(bank_world(deposit_share_bps=1000).scenario,fiscal=fiscal_config(budget=10))
            s=Simulation(c)
            s.state.transfer("household",0,"savings",0,100,"opening_savings")
        s.run(2)
        checkpoint_save(path,s.scenario,s.state,s.rng.bit_generator.state)
    else:
        c,state,rng=checkpoint_load(path)
        s=Simulation(c,state=state,rng_state=rng)
    rows[fmt]=[p.metrics for p in s.run(3)]
    checkpoint_save(root/f"{fmt}-{mode}.npz",s.scenario,s.state,s.rng.bit_generator.state)
print(json.dumps(rows,sort_keys=True,allow_nan=False))
"""

def probe(source,mode,root):
    env=dict(os.environ,PYTHONPATH=os.pathsep.join(map(str,[source/"src",source/"tests"])))
    p=subprocess.run([sys.executable,"-c",PROBE,mode,str(root)],cwd=source,env=env,capture_output=True,text=True)
    if p.returncode:
        raise RuntimeError(p.stderr)
    return json.loads(p.stdout)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--previous",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--version",default="0.2.0.dev0",help="version the previous source must report")
    args=parser.parse_args()
    current=Path(__file__).resolve().parents[2]
    with tempfile.TemporaryDirectory() as temp:
        root=Path(temp)
        previous=probe(args.previous.resolve(),"old",root)
        candidate=probe(current,"new",root)
        assert previous==candidate,"migrated trajectories differ"
        cases=[]
        for fmt in range(3,14):
            with np.load(root/f"{fmt}.npz",allow_pickle=False) as original:
                assert int(original["checkpoint_version"])==fmt
                assert str(original["software_version"])==args.version
            with np.load(root/f"{fmt}-old.npz",allow_pickle=False) as a, np.load(root/f"{fmt}-new.npz",allow_pickle=False) as b:
                assert set(a.files)==set(b.files)
                for field in a.files:
                    if field!="software_version":
                        assert np.array_equal(a[field],b[field]),(fmt,field)
                cases.append({"format":fmt,"periods":3,"matched_state_members":len(a.files)-1})
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps({"status":"PASS","previous_version":args.version,"cases":cases},indent=2)+"\n",encoding="utf-8")
    print(args.output.read_text(encoding="utf-8"))

if __name__=="__main__":
    main()
