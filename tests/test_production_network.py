from dataclasses import replace
from copy import deepcopy
import pytest
import numpy as np
from civitas.model import Scenario,Sector
from civitas.engine import Simulation
from civitas.persistence import checkpoint_save,checkpoint_load
from civitas.production_network import ProductionNetwork,Input
from civitas.physical_audit import capture_physical_opening,audit_physical_period,PhysicalAuditError

def scenario():
    catalog={"schema_version":1,"units":[{"id":"item","dimension":"count","numerator":1,"denominator":1}],
        "commodities":[{"id":cid,"unit":"item","grade":"standard","kind":kind} for cid,kind in
                       [("raw","intermediate"),("part","intermediate"),("final","final"),("resource","resource"),("capital","capital")]],
        "sector_outputs":["raw","part","final"],"resource":"resource","capital":"capital"}
    recipes={"schema_version":1,"recipes":[{"output":cid,"capacity_units":2,
            "inputs":[{"commodity":inp,"numerator":1,"denominator":1}] if inp else []}
            for cid,inp in [("raw",None),("part","raw"),("final","part")]]}
    return Scenario(name="three_stage",population=20,household_size=1,firms_per_sector=1,
        initial_household_cash_cents=100,initial_firm_cash_cents=1000,
        labor_participation=1.0,initial_resource=100,resource_capacity=100,regeneration_rate=0,
        dividend_share=0,price_adjustment=0,hiring_expectation_rule="stationary",
        cost_basis_accounting_enabled=True,transaction_trace=True,
        sectors=(Sector("raw",0,10,0,1.0,1),Sector("part",0,20,0,1.0,1),Sector("final",1,30,0,1.0,1)),
        commodity_catalog=catalog,production_network=recipes)

def sim():
    s=Simulation(scenario());s.state.skills.fill(1);return s

def test_three_stage_no_same_period_input_reuse(tmp_path):
    s=sim()
    p=s.step()
    assert p.metrics["production_by_sector"]=={"raw":2,"part":0,"final":0}
    p=s.step()
    assert p.metrics["production_by_sector"]["part"]==2
    assert p.metrics["production_by_sector"]["final"]==0
    assert p.metrics["intermediate_purchases_cents"]==20
    cp=tmp_path/"network.npz"
    checkpoint_save(cp,s.scenario,s.state,s.rng.bit_generator.state)
    cfg,restored,rng=checkpoint_load(cp)
    p=s.step()
    q=Simulation(cfg,state=restored,rng_state=rng).step()
    assert p.metrics==q.metrics and p.physical_transactions==q.physical_transactions
    assert p.metrics["production_by_sector"]["final"]==2
    for key in ("goods_discrepancy_units","firm_cashflow_discrepancy_cents","firm_book_equity_discrepancy_cents","money_discrepancy_cents"):
        assert p.metrics[key]==0

def test_binding_input_and_no_cash():
    s=sim();s.step()
    # buyer can fund only one raw input
    s.state.transfer("firm",1,"firm",2,985,"opening_reallocation")
    p=s.step()
    assert p.metrics["production_by_sector"]["part"]==1
    assert p.metrics["intermediate_inputs_used"]["raw"]==1
    assert p.metrics["intermediate_purchases_cents"]==10

def test_recipe_rounding_and_schema():
    assert Input("raw",3,2).required(3)==5
    c=scenario()
    bad=deepcopy(c.production_network)
    bad["recipes"][1]["inputs"][0]["denominator"]=0
    with pytest.raises(ValueError):replace(c,production_network=bad).validate()
    bad=deepcopy(c.production_network);bad["recipes"][1]["inputs"][0]["commodity"]="final"
    with pytest.raises(ValueError):replace(c,production_network=bad).validate()

def test_tampered_recipe_evidence_rejected():
    s=sim();s.step();opening=capture_physical_opening(s.state)
    p=s.step()
    bad=deepcopy(p)
    next(e for e in bad.physical_transactions if e["kind"]=="intermediate_use")["units"]+=1
    with pytest.raises(PhysicalAuditError):audit_physical_period(opening,s.state,bad,s.scenario)

def test_cycle_without_opening_inputs_cannot_bootstrap():
    c=scenario();recipes=deepcopy(c.production_network)
    recipes["recipes"][0]["inputs"]=[{"commodity":"part","numerator":1,"denominator":1}]
    s=Simulation(replace(c,production_network=recipes));s.state.skills.fill(1)
    assert all(p.metrics["production_units"]==0 for p in s.run(3))
