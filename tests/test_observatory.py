import json
from copy import deepcopy
from civitas import sdk
from civitas.observatory import network_snapshot,inspect
from civitas.society_genesis import default_society_plan
from civitas.world_genesis import resolve_plan
from civitas.engine import Simulation
from civitas.cli import main
import pytest

def test_observatory_real_records(tmp_path):
    c=resolve_plan(default_society_plan(mode="configured",population=16,seed=101))
    path=tmp_path/"run";sdk.run(c,path,steps=4)
    assert sdk.audit_run(path)["exact_replay"]
    report=inspect(path)
    assert len(report["observations"])==4
    assert report["timeline"] and report["closing_network"]["step"]==4
    assert report["closing_network"]["metrics"]["living"]==report["observations"][-1]["population"]
    out=tmp_path/"obs"
    assert main(["observatory","--run",str(path),"--output",str(out),"--no-figures"])==0
    assert json.loads((out/"observatory.json").read_text())["runs"][0]==report
    with pytest.raises(ValueError):sdk.observatory([path,path],tmp_path/"duplicate",figures=False)

def test_graph_operational_measures():
    c=resolve_plan(default_society_plan(mode="configured",population=8,seed=101))
    state=Simulation(c).state
    state.social.edges=[[0,1],[0,2],[1,2]]
    m=network_snapshot(state)["metrics"]
    assert m["components"]==6 and m["largest_component"]==3 and m["isolates"]==5
    assert m["transitivity"]==1
