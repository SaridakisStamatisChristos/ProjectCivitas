from dataclasses import replace
from copy import deepcopy
import pytest
from civitas.engine import Simulation
from civitas.persistence import checkpoint_save,checkpoint_load
from civitas.logistics_audit import audit_logistics,LogisticsAuditError
from test_production_network import scenario

def buffered(lead=1,spoilage=0,capacity=4,transport=2):
    c=scenario()
    raw=deepcopy(c.production_network)
    raw["logistics"]={"lead_periods":lead,"storage_capacity":capacity,"transport_capacity":transport,
                       "buffer_batches":2,"spoilage_bps":spoilage}
    return replace(c,production_network=raw)

def sim(**kwargs):
    s=Simulation(buffered(**kwargs));s.state.skills.fill(1);return s

def test_transit_title_and_checkpoint_exact_replay(tmp_path):
    s=sim(lead=2);p,q=s.run(2)
    assert q.metrics["pending_shipments"]==1
    assert q.metrics["production_by_sector"]["part"]==0
    x=s.state.logistics.shipments[0]
    assert x["buyer"]==1 and x["commodity"]==0 and x["units"]==2
    assert s.state.input_basis(1)==20
    cp=tmp_path/"transit.npz";checkpoint_save(cp,s.scenario,s.state,s.rng.bit_generator.state)
    cfg,state,rng=checkpoint_load(cp)
    other=Simulation(cfg,state=state,rng_state=rng)
    a,b=s.run(5),other.run(5)
    assert [p.metrics for p in a]==[p.metrics for p in b]
    assert s.state.logistics.to_dict()==other.state.logistics.to_dict()
    assert any(p.metrics["production_by_sector"]["part"]>0 for p in a)
    assert all(p.metrics["goods_discrepancy_units"]==0 for p in a)

def test_immediate_delivery_and_transport_limit():
    s=sim(lead=0,transport=1);s.step();p=s.step()
    assert p.metrics["production_by_sector"]["part"]==1
    assert p.metrics["pending_shipments"]==0
    assert p.metrics["intermediate_purchases_cents"]==10
    assert p.metrics["firm_book_equity_discrepancy_cents"]==0

def test_spoilage_consumes_units_and_basis():
    s=sim(lead=1,spoilage=10000)
    p=s.run(5)
    assert all(q.metrics["production_by_sector"]["part"]==0 for q in p)
    assert sum(s.state.logistics.wasted)>0
    assert sum(q.metrics["input_spoilage_basis_cents"] for q in p)>0

def test_replay_rejects_duplicate_delivery():
    s=sim(lead=1);s.run(2)
    opening=s.state.logistics.to_dict();p=s.step()
    bad=deepcopy(p)
    e=next(e for e in bad.physical_transactions if e["kind"]=="input_arrival")
    bad.physical_transactions.insert(0,e.copy())
    with pytest.raises(LogisticsAuditError):audit_logistics(opening,s.state,bad,s.scenario)

def test_invalid_checkpoint_title_rejected():
    s=sim(lead=2);s.run(2)
    s.state.logistics.shipments.append(s.state.logistics.shipments[0].copy())
    with pytest.raises(ValueError):s.state.validate_dimensions(s.scenario)
