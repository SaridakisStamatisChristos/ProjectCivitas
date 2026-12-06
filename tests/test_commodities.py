from dataclasses import replace
import pytest
from civitas.commodities import CommodityCatalog, Quantity, StockLocation
from civitas.engine import Simulation
from civitas.model import Scenario
from civitas.persistence import checkpoint_save, checkpoint_load

def catalog():
    return {"schema_version":1,
        "units":[{"id":i,"dimension":d,"numerator":n,"denominator":1}
                 for i,d,n in [("kg","mass",1),("tonne","mass",1000),("item","count",1)]],
        "commodities":[{"id":i,"unit":u,"kind":k,"grade":g} for i,u,k,g in [
            ("food","kg","final","food_grade"),("goods","item","dual_use","standard"),
            ("services","item","final","standard"),("ore","kg","resource","raw"),
            ("machine","item","capital","standard"),("steel_a","kg","intermediate","a"),
            ("steel_b","kg","intermediate","b")]],
        "sector_outputs":["food","goods","services"],"resource":"ore","capital":"machine"}

def test_exact_conversion_and_fungibility():
    c=CommodityCatalog.from_dict(catalog())
    assert c.convert(Quantity("steel_a","tonne",2),"kg").quanta==2000
    assert c.add(Quantity("steel_a","kg",1000),Quantity("steel_a","tonne",1)).quanta==2000
    with pytest.raises(ValueError): c.add(Quantity("steel_a","kg",1),Quantity("steel_b","kg",1))
    with pytest.raises(ValueError): c.convert(Quantity("steel_a","kg",1),"item")
    with pytest.raises(ValueError): c.convert(Quantity("steel_a","kg",1),"tonne")
    with pytest.raises(OverflowError): c.convert(Quantity("steel_a","tonne",2**63-1),"kg")

@pytest.mark.parametrize("value",[-1,1.2,True,2**63])
def test_bad_quantity(value):
    with pytest.raises((ValueError,OverflowError)): Quantity("food","kg",value)

def test_bad_catalog_and_location():
    raw=catalog(); raw["commodities"].append(raw["commodities"][0])
    with pytest.raises(ValueError): CommodityCatalog.from_dict(raw)
    with pytest.raises(ValueError): StockLocation("firm_slot",-1,"finished")
    raw=catalog(); raw["commodities"][3]["unit"]="unknown"
    with pytest.raises(ValueError): CommodityCatalog.from_dict(raw)

def test_opt_in_snapshot_legacy_parity_and_restart(tmp_path):
    base=Scenario(name="typed",population=32,transaction_trace=True)
    typed=replace(base,commodity_catalog=catalog())
    a,b=Simulation(base),Simulation(typed)
    first,second=a.step(),b.step()
    assert {k:second.metrics[k] for k in first.metrics}==first.metrics
    assert second.metrics["commodity_opening_balances"]["ore"]==base.initial_resource
    assert second.metrics["commodity_closing_balances"]["ore"]==b.state.resource
    assert second.metrics["commodity_closing_balances"]["food"]==sum(map(int,b.state.inventory[:2]))
    path=tmp_path/"typed.npz"
    checkpoint_save(path,typed,b.state,b.rng.bit_generator.state)
    cfg,state,rng=checkpoint_load(path)
    assert Simulation(cfg,state=state,rng_state=rng).step().metrics==b.step().metrics
    assert "commodity_catalog" not in base.to_dict()

def test_incompatible_capital_conversion():
    raw=catalog();raw["commodities"][4]["unit"]="kg"
    with pytest.raises(ValueError,match="capital conversion"):
        replace(Scenario(name="bad",capital_enabled=True),commodity_catalog=raw).validate()
