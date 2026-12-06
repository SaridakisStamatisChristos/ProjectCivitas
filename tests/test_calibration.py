from dataclasses import replace
from copy import deepcopy
import hashlib
import pytest
from civitas.calibration import (compile_calibration,load_dataset,calibrate,score,Target,Dataset)
from civitas.experiments import read_json,atomic_json
from civitas.model import Scenario
from research.run_calibration import synthetic_example

def test_synthetic_reference_recovery(tmp_path):
    r=synthetic_example(tmp_path)
    assert r["candidate_count"]==9 and r["training_loss"]==0 and r["holdout"]["loss"]==0
    assert r["validation_scope"]=="synthetic self-recovery only"
    assert all("holdout" not in c for c in r["candidates"])

def test_manual_objective():
    a=Target("train",1,"production_units","model_output_units_per_period",10,2,1)
    b=replace(a,step=2,value=5,scale=1,weight=3)
    loss,_=score((a,b),{a.key:dict(mean=14,sample_sd=None,n=1),b.key:dict(mean=6,sample_sd=None,n=1)})
    assert loss==1.75

def test_holdout_cannot_select_candidate(tmp_path):
    r=synthetic_example(tmp_path)
    p=read_json(tmp_path/"plan.json")
    d=load_dataset(tmp_path/"observations.csv",tmp_path/"dataset.json")
    changed=Dataset(d.metadata,tuple(replace(t,value=t.value*0.5) if t.split=="holdout" else t for t in d.observations))
    q=calibrate(p,changed)
    assert r["selected_parameters"]==q["selected_parameters"]
    assert r["training_loss"]==q["training_loss"]==0 and q["holdout"]["loss"]>0

def test_dataset_hash_and_unit_reject(tmp_path):
    synthetic_example(tmp_path)
    path=tmp_path/"observations.csv";meta=tmp_path/"dataset.json"
    old=path.read_text();path.write_text(old.replace("model_output_units_per_period","GDP"))
    with pytest.raises(ValueError,match="checksum"):load_dataset(path,meta)
    m=read_json(meta);m["csv_sha256"]=hashlib.sha256(path.read_bytes()).hexdigest();atomic_json(meta,m)
    with pytest.raises(ValueError,match="unit"):load_dataset(path,meta)
    m["license"]="";atomic_json(meta,m)
    with pytest.raises(ValueError,match="license"):load_dataset(path,meta)

def test_seed_leakage_and_bounds():
    p=dict(schema_version=1,base=Scenario(name="tiny",population=8,steps=2).to_dict(),
           parameters={"automation_base":[0,1]},train_seeds=[1],holdout_seeds=[1],tie_tolerance=0)
    with pytest.raises(ValueError,match="overlap"):compile_calibration(p)
    p["holdout_seeds"]=[2];p["parameters"]={"automation_base":[True,0.1]}
    with pytest.raises(ValueError):compile_calibration(p)

def test_nonidentifiable_grid_reported():
    base=Scenario(name="nonidentifiable",population=8,steps=2,labor_participation=0)
    p=dict(schema_version=1,base=base.to_dict(),parameters={"automation_base":[0,1]},
           train_seeds=[1],holdout_seeds=[2],tie_tolerance=0)
    t=Target("train",1,"production_units","model_output_units_per_period",0,1,1)
    d=Dataset({"synthetic":True},(t,replace(t,split="holdout",step=2)))
    r=calibrate(p,d)
    assert r["identifiability"]=="nonunique_on_grid"
    assert len(r["near_optimal_parameters"])==2 and r["holdout"]["loss"]==0

def test_mixed_commodity_aggregate_calibration_rejected():
    from pathlib import Path
    from civitas.calibration import predictions
    c=Scenario.from_file(Path(__file__).resolve().parents[1]/"scenarios/production_network.json")
    raw=deepcopy(c.commodity_catalog)
    raw["units"].append(dict(id="kg",dimension="mass",numerator=1,denominator=1))
    next(x for x in raw["commodities"] if x["id"]=="raw")["unit"]="kg"
    c=replace(c,commodity_catalog=raw)
    c.validate()
    t=Target("train",1,"production_units","model_output_units_per_period",0,1,1)
    with pytest.raises(ValueError,match="mixed commodity units"):predictions(c,[1],(t,))
