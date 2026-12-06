from dataclasses import replace
from copy import deepcopy
import pytest
from civitas.engine import Simulation
from civitas.society_genesis import default_society_plan
from civitas.world_genesis import resolve_plan
from civitas.societies import allowed,settle,validate_config

def scenario(routes,shocks=()):
    plan=default_society_plan(mode="configured",seed=101,population=24)
    plan["base_scenario"]["societies"]={"version":1,"routes":{k:deepcopy(routes) for k in ("trade","migration","knowledge")},"shocks":list(shocks)}
    return resolve_plan(plan)

def test_exchange_and_isolation():
    open_c=scenario([[0,1],[1,0]])
    closed_c=scenario([])
    a=Simulation(open_c);b=Simulation(closed_c)
    ar=a.run(6);br=b.run(6)
    assert sum(x.metrics["cross_region_trade_cents"] for x in ar)>0
    assert sum(x.metrics["cross_region_trade_cents"] for x in br)==0
    assert sum(x.metrics["cross_region_migrants"] for x in ar)>0
    assert sum(x.metrics["cross_region_migrants"] for x in br)==0
    assert sum(x.metrics["cross_region_knowledge_exchanges"] for x in ar)>0
    assert sum(x.metrics["cross_region_knowledge_exchanges"] for x in br)==0
    for sim,rs in ((a,ar),(b,br)):
        assert sim.state.total_money()==sim.state.initial_total_money
        assert all(sum(x.metrics["regional_trade_net_cents"].values())==0 for x in rs)
    assert any(e.get("reason")=="society_embargo" for x in br for e in x.technology_transactions)

def test_temporary_embargo():
    shock=dict(id="embargo",channel="trade",origin=0,destination=1,start=1,end=4,allowed=False)
    c=scenario([[0,1],[1,0]],[shock]);sim=Simulation(c);rs=sim.run(6)
    assert not allowed(c,"trade",0,1,1) and allowed(c,"trade",0,1,4)
    for p in rs[1:4]:
        assert not any(e["kind"] in {"consumer_sale","convert_capital","intermediate_use","input_dispatch","salvage_inventory","salvage_capital"} and e["origin"]==0 and e["destination"]==1 for e in p.society_transactions)
    assert [e["allowed"] for p in rs for e in p.society_transactions if e["kind"]=="route_shock"]==[False,True]
    bad=deepcopy(c.societies);bad["shocks"].append(dict(shock,id="overlap",start=2))
    with pytest.raises(ValueError):validate_config(bad,c)

def test_cash_audit_rejects_unpaired_sale():
    c=scenario([[0,1],[1,0]]);sim=Simulation(c);p=sim.step()
    p=deepcopy(p)
    p.transactions.append(dict(source="household",source_id=0,destination="firm",destination_id=1,cents=1,reason="sale"))
    with pytest.raises(AssertionError):settle(sim.state,c,p)
