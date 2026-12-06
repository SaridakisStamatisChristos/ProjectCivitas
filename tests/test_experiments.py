from pathlib import Path
from copy import deepcopy
import pytest
from civitas.model import Scenario
from civitas.experiments import (compile_plan,run_suite,verify_suite,estimate,paired,
                                 read_json,atomic_json,sealed,unseal)

def plan():
    return dict(schema_version=1,base=Scenario(name="grid",population=40,steps=4).to_dict(),
                seeds=[1,2],factors={"price_adjustment":[0,0.02],"hiring_expectation_rule":["adaptive","stationary"]},
                shocks=[dict(kind="automation",step=2,value=0.1)],
                require_matched_initial=True,require_matched_rng=True)

def test_known_paired_statistics():
    assert estimate([2,4,6])["mean"]==4
    assert estimate([2,4,6])["sample_sd"]==2
    assert paired({1:2,2:4},{2:8,1:3})["mean"]==2.5
    with pytest.raises(ValueError):paired({1:1},{2:1})
    assert estimate([None,None])["n"]==0

def test_resume_identical_complete_suite(tmp_path):
    p=plan();a=tmp_path/"a";b=tmp_path/"b"
    partial=run_suite(a,p,max_new_cells=3)
    assert partial["completed"]==3 and partial["expected"]==8
    with pytest.raises(ValueError,match="missing"):verify_suite(a)
    cell=next((a/"cells").glob("*.json"));before=cell.read_bytes()
    first=run_suite(a,p);second=run_suite(b,p)
    assert first==second==verify_suite(a)
    assert first["simulations"]==8 and first["periods"]==32
    assert cell.read_bytes()==before
    assert all(x["initial"] and x["end_rng"] for x in first["matching"].values())
    assert {x.name:x.read_bytes() for x in (a/"cells").glob("*.json")}=={x.name:x.read_bytes() for x in (b/"cells").glob("*.json")}

def test_reject_corrupt_or_unexpected_cell(tmp_path):
    p=plan();run_suite(tmp_path,p)
    path=next((tmp_path/"cells").glob("*.json"))
    original=read_json(path);record=deepcopy(original);record["periods"][0]["production_units"]+=1
    atomic_json(path,record)
    with pytest.raises(ValueError,match="checksum"):run_suite(tmp_path,p)
    assert list((tmp_path/"failures").glob("*.json"))
    atomic_json(path,original)
    # Even a recomputed checksum cannot repair missing periods.
    record=unseal(original);record["periods"].pop()
    atomic_json(path,sealed(record))
    with pytest.raises(ValueError,match="period"):verify_suite(tmp_path)

def test_changed_plan_rejected(tmp_path):
    p=plan();run_suite(tmp_path,p,max_new_cells=1)
    p["seeds"]=[3,4]
    with pytest.raises(ValueError,match="changed"):run_suite(tmp_path,p)

def test_plan_bounds_and_shocks():
    p=plan();cells=compile_plan(p)
    assert len(cells)==8 and all(c.scenario.automation_shock_step==2 for c in cells)
    p["shocks"][0]["step"]=4
    with pytest.raises(ValueError,match="outside"):compile_plan(p)
    p=plan();p["factors"]["name"]=["invalid"]
    with pytest.raises(ValueError):compile_plan(p)
