from copy import deepcopy
from dataclasses import replace
import pytest
from civitas.model import Scenario,Sector
from civitas.engine import Simulation
from civitas.persistence import checkpoint_save,checkpoint_load
from civitas.physical_audit import capture_physical_opening,audit_physical_period,PhysicalAuditError
from test_technology import technique
from test_adoption import request
from test_production_network import scenario as network_world

def world(**kwargs):
    base=dict(name="fixed demand",population=20,household_size=1,firms_per_sector=1,initial_household_cash_cents=100000,initial_firm_cash_cents=100000,labor_participation=1,price_adjustment=0,output_inventory_buffer=0,hiring_expectation_rule="stationary",capital_enabled=True,initial_capital_units_per_firm=50,capital_depreciation_rate=0,capital_investment_budget_share=0,cost_basis_accounting_enabled=True,firm_lifecycle_enabled=True,firm_identity_mode="legal_entity_v1",transaction_trace=True,dividend_share=0,
        sectors=(Sector("food",0,10,0,1.0,1),Sector("goods",1,10,0,1.0,1),Sector("services",0,10,0,1.0,1)))
    base.update(kwargs);return Scenario(**base)

def tech_config(c,t=None,entry=None,firm=1):
    t=technique(productivity_bps=20000,resource_per_unit=0) if t is None else t
    raw=dict(version=1,techniques=[t],initially_known=["process@1"],releases=[],adoption=dict(mode="open",requests=[request(firm_id=firm,delay=1,skill_gain_bps=0)]),deployment=dict(version=1,sector_entry=entry or {}))
    return replace(c,technology=raw)

def test_fixed_demand_productivity_and_zero_resource():
    c=tech_config(world(resource_extraction_fee_cents_per_unit=1));control=replace(c,technology={k:v for k,v in c.technology.items() if k!="deployment"})
    a,b=Simulation(c),Simulation(control);a.state.skills.fill(1);b.state.skills.fill(1)
    a.step();b.step();p,q=a.step(),b.step()
    assert p.metrics["production_by_sector"]["goods"]==q.metrics["production_by_sector"]["goods"]==20
    assert p.metrics["employed"]==10 and q.metrics["employed"]==20
    assert p.metrics["technology_deployed_output_units"]==20
    assert p.metrics["resource_extracted"]==0 and q.metrics["resource_extracted"]==20
    assert p.metrics["money_discrepancy_cents"]==0

def test_capital_bound_and_sector_entry(tmp_path):
    c=tech_config(world(initial_capital_units_per_firm=3),technique(capital_min_units=2,productivity_bps=20000,resource_per_unit=1),{"goods":"process@1"})
    s=Simulation(c);s.state.skills.fill(1);p=s.step();assert p.metrics["production_by_sector"]["goods"]==0
    file=tmp_path/"entry.npz";checkpoint_save(file,c,s.state,s.rng.bit_generator.state)
    cfg,st,rng=checkpoint_load(file);other=Simulation(cfg,state=st,rng_state=rng)
    p,q=s.step(),other.step();assert p.metrics==q.metrics and p.physical_transactions==q.physical_transactions
    assert p.metrics["production_by_sector"]["goods"]==6 and p.metrics["employed"]==3

def test_adopted_recipe_procurement_and_tamper():
    base=network_world();base=replace(base,firm_lifecycle_enabled=True,firm_identity_mode="legal_entity_v1")
    t=technique(sector="final",productivity_bps=20000,resource_per_unit=2,capacity_units=2,inputs=[dict(commodity="raw",numerator=1,denominator=1)])
    c=tech_config(base,t,firm=2);s=Simulation(c);s.state.skills.fill(1)
    s.step();observed=False
    for _ in range(5):
        opening=capture_physical_opening(s.state);p=s.step()
        if p.metrics["production_by_sector"]["final"]:
            output=p.metrics["production_by_sector"]["final"]
            assert sum(e["units"] for e in p.physical_transactions if e["kind"]=="intermediate_use" and e["buyer"]==2 and e["commodity"]=="raw")==output
            assert next(e for e in p.physical_transactions if e["kind"]=="manufacture" and e["firm"]==2)["resource_units"]==2*output
            bad=deepcopy(p);next(e for e in bad.physical_transactions if e["kind"]=="manufacture" and e["firm"]==2)["resource_units"]-=1
            with pytest.raises(PhysicalAuditError):audit_physical_period(opening,s.state,bad,c)
            observed=True;break
    assert observed

def test_skill_floor_and_training():
    c=tech_config(world(),technique(skill_floor_bps=10000,productivity_bps=20000))
    s=Simulation(c);s.state.skills.fill(.5)
    s.step();p=s.step();assert p.technology_transactions[-1]["status"]=="cancelled" and p.technology_transactions[-1]["reason"]=="skill"

def test_buffered_adopted_recipe():
    from test_network_logistics import buffered
    base=replace(buffered(lead=1),firm_lifecycle_enabled=True,firm_identity_mode="legal_entity_v1")
    t=technique(sector="final",resource_per_unit=1,capacity_units=2,inputs=[dict(commodity="raw",numerator=1,denominator=1)])
    c=tech_config(base,t,firm=2);s=Simulation(c);s.state.skills.fill(1)
    records=s.run(8)
    assert any(p.metrics["production_by_sector"]["final"]>0 for p in records)
    for p in records[1:]:
        assert sum(e["units"] for e in p.physical_transactions if e["kind"]=="input_consume" and e["buyer"]==2 and e["commodity"]==0)==p.metrics["production_by_sector"]["final"]
        assert p.metrics["goods_discrepancy_units"]==0

def test_adopted_technology_preserves_environment():
    from test_environment import environmental
    base=replace(environmental(ore=10),firm_lifecycle_enabled=True,firm_identity_mode="legal_entity_v1")
    t=technique(sector="raw",resource_per_unit=0,capacity_units=2)
    c=tech_config(base,t,firm=0);s=Simulation(c);s.state.skills.fill(1)
    p,q=s.run(2)
    assert q.metrics["technology_deployed_firms"]==1
    assert q.metrics["environment_extracted"]["ore"]==q.metrics["production_by_sector"]["raw"]
    assert q.metrics["environment_emitted"]["pollution"]==2*q.metrics["production_by_sector"]["raw"]
    assert all(v==0 for v in q.metrics["environment_discrepancies"].values())
