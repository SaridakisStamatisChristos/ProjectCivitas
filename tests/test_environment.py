from copy import deepcopy
from dataclasses import replace
import pytest
from civitas.engine import Simulation
from civitas.persistence import checkpoint_save,checkpoint_load
from civitas.environment_audit import audit_environment,EnvironmentalAuditError
from test_production_network import scenario

def environmental(ore=3,water=4,harvest=10,renewal="linear",rate=2500,emission_cap=10):
    c=scenario()
    catalog=deepcopy(c.commodity_catalog)
    catalog["commodities"] += [{"id":x,"unit":"item","kind":k,"grade":"standard"} for x,k in
                              [("ore","resource"),("water","resource"),("pollution","emission")]]
    raw=deepcopy(c.production_network)
    raw["environment"]={"schema_version":1,
        "resources":[{"commodity":"ore","capacity":10,"initial":ore,"flow_limit":harvest,"renewal":"none","rate_bps":0},
                     {"commodity":"water","capacity":8,"initial":water,"flow_limit":10,"renewal":renewal,"rate_bps":rate}],
        "emissions":[{"commodity":"pollution","capacity":emission_cap,"initial":0,"flow_limit":10,"renewal":"fractional_sink","rate_bps":5000}],
        "requirements":[{"output":cid,"inputs":[{"commodity":"ore","numerator":1,"denominator":1},
                         {"commodity":"water","numerator":2,"denominator":1}] if cid=="raw" else [],
                         "emissions":[{"commodity":"pollution","numerator":2,"denominator":1}] if cid=="raw" else []}
                         for cid in ("raw","part","final")]}
    return replace(c,production_network=raw,commodity_catalog=catalog)

def sim(**kwargs):
    s=Simulation(environmental(**kwargs));s.state.skills.fill(1);return s

def test_multiple_resource_bottleneck_and_emissions(tmp_path):
    s=sim(ore=1);p=s.step()
    assert p.metrics["production_by_sector"]["raw"]==1
    assert p.metrics["environment_extracted"]=={"ore":1,"water":2}
    assert p.metrics["environment_regenerated"]["water"]==2
    assert p.metrics["environment_emitted"]["pollution"]==2
    assert p.metrics["environment_stocks"]["ore"]==0
    cp=tmp_path/"environment.npz";checkpoint_save(cp,s.scenario,s.state,s.rng.bit_generator.state)
    cfg,state,rng=checkpoint_load(cp);other=Simulation(cfg,state=state,rng_state=rng)
    p=s.step();q=other.step()
    assert p.metrics==q.metrics
    assert p.metrics["production_by_sector"]["raw"]==0
    assert p.metrics["environment_sunk"]["pollution"]==1
    assert all(v==0 for v in p.metrics["environment_discrepancies"].values())

def test_renewable_zero_recovery_and_nonrenewable_zero_absorbing():
    s=sim(water=0,renewal="logistic");p=s.step()
    assert p.metrics["production_by_sector"]["raw"]==0
    assert p.metrics["environment_regenerated"]["water"]==0
    s=sim(water=0,renewal="linear");p=s.step()
    assert p.metrics["production_by_sector"]["raw"]==1
    assert p.metrics["environment_regenerated"]["water"]==2
    s=sim(ore=0);p=s.step()
    assert p.metrics["production_by_sector"]["raw"]==0

def test_extraction_cap_and_pollution_capacity():
    assert sim(harvest=1).step().metrics["production_by_sector"]["raw"]==1
    assert sim(emission_cap=2).step().metrics["production_by_sector"]["raw"]==1
    assert sim(emission_cap=1).step().metrics["production_by_sector"]["raw"]==0

def test_environment_audit_rejects_tampered_sink_or_extraction():
    s=sim();opening=s.state.environment.to_dict();p=s.step()
    bad=deepcopy(p)
    next(e for e in bad.physical_transactions if e["kind"]=="environment_extract")["units"]+=1
    with pytest.raises(EnvironmentalAuditError):audit_environment(opening,s.state,bad,s.scenario)

def test_invalid_resource_type_rejected():
    c=environmental();raw=deepcopy(c.production_network)
    raw["environment"]["resources"][0]["commodity"]="pollution"
    with pytest.raises(ValueError):replace(c,production_network=raw).validate()
