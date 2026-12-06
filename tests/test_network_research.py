from copy import deepcopy
from civitas.engine import Simulation
from civitas.commodity_audit import audit_commodity_balances,CommodityAuditError
from civitas.physical_audit import capture_physical_opening
from civitas.persistence import checkpoint_save,checkpoint_load
from research.run_production_network import configuration,engineered_failure
import pytest

def test_full_network_legal_failure_with_pending_title_and_recovery(tmp_path):
    c=configuration(1,"failure",1000,12);s=Simulation(c)
    s.run(2)
    shock=engineered_failure(s)
    p=s.step()
    assert s.state.firm_registry.records[shock["legal_id"]].closed_step==s.state.step
    assert any(e["kind"]=="shipment_disposal" for e in p.physical_transactions)
    assert p.metrics["input_liquidation_basis_cents"]>0
    assert all(v==0 for v in p.metrics["commodity_discrepancies"].values())
    path=tmp_path/"integrated.npz";checkpoint_save(path,c,s.state,s.rng.bit_generator.state)
    cfg,restored,rng=checkpoint_load(path)
    other=Simulation(cfg,state=restored,rng_state=rng)
    assert s.step().metrics==other.step().metrics
    assert s.state.firm_registry.to_dict()==other.state.firm_registry.to_dict()

def test_typed_replay_rejects_mixed_unit_metric_tampering():
    s=Simulation(configuration(2,"buffered",1000,8))
    opening=capture_physical_opening(s.state);p=s.step()
    wrong=deepcopy(p);wrong.metrics["commodity_closing_balances"]["water"]+=1
    with pytest.raises(CommodityAuditError):audit_commodity_balances(opening,s.state,wrong,s.scenario)
