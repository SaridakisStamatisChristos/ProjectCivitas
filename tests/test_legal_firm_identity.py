from copy import deepcopy
from dataclasses import replace
import numpy as np
import pytest
from civitas.engine import Simulation
from civitas.persistence import checkpoint_save, checkpoint_load
from civitas.firm_identity_audit import audit_firm_identity, FirmIdentityAuditError
from test_firm_lifecycle import scenario, bankrupt

def legal(**kwargs):
    return scenario(firm_identity_mode="legal_entity_v1",**kwargs)

def test_legal_id_never_reused_and_stale_contract_rejected(tmp_path):
    sim=Simulation(legal())
    s=bankrupt(sim)
    assert s.loans[0].borrower_legal_id==0
    before=deepcopy(s.loans[0])
    p=sim.step()
    assert p.firm_period_ids==[0,1]
    assert s.firm_registry.records[0].closed_step==1
    assert s.firm_registry.active_ids==[None,1]
    with pytest.raises(ValueError,match="stale"):
        s.firm_registry.resolve(0)
    path=tmp_path/"legal.npz"
    checkpoint_save(path,sim.scenario,s,sim.rng.bit_generator.state)
    with np.load(path,allow_pickle=False) as z:
        assert int(z["checkpoint_version"])==7
    cfg,state,rng=checkpoint_load(path)
    restored=Simulation(cfg,state=state,rng_state=rng)
    a,b=sim.step(),restored.step()
    assert a.metrics==b.metrics
    assert a.firm_identity_transactions==b.firm_identity_transactions
    assert s.firm_registry.to_dict()==state.firm_registry.to_dict()
    assert s.firm_registry.active_ids==[2,1]
    assert s.firm_registry.resolve(2)==0
    assert a.firm_period_ids==[2,1]
    assert s.firm_registry.id_at_period(0,1)==0
    assert s.firm_registry.id_at_period(0,2)==2
    assert s.firm_registry.records[2].capitalization_cents==60
    s.loans.append(before)
    s.firm_loan_liabilities_cents[0]=before.outstanding_cents
    s.household_loan_assets_cents[before.lender_household]=before.outstanding_cents
    with pytest.raises(ValueError,match="stale"):
        s.validate()

def test_registry_fails_closed_on_missing_history():
    legacy=Simulation(scenario())
    with pytest.raises(ValueError,match="identity mode"):
        Simulation(legal(),state=legacy.state)

def test_registry_history_tamper_detected():
    sim=Simulation(legal())
    bankrupt(sim)
    opening=deepcopy(sim.state.firm_registry)
    period=sim.step()
    tampered=deepcopy(period)
    tampered.firm_identity_transactions[0]["record"]["firm_id"]=99
    with pytest.raises(FirmIdentityAuditError):
        audit_firm_identity(opening,sim.state,tampered)

def test_unfunded_entry_does_not_consume_identity():
    sim=Simulation(legal(firm_reentry_contribution_cents=100_000))
    bankrupt(sim)
    sim.run(2)
    assert len(sim.state.firm_registry.records)==2
    assert sim.state.firm_registry.active_ids==[None,1]

def test_legacy_config_excludes_opt_in_identity():
    assert "firm_identity_mode" not in scenario().to_dict()
    with pytest.raises(ValueError):
        replace(scenario(firm_lifecycle_enabled=False,firm_reentry_enabled=False),firm_identity_mode="legal_entity_v1").validate()

def test_legal_loan_checkpoint_at_opening(tmp_path):
    sim=Simulation(legal())
    bankrupt(sim)
    p=tmp_path/"loan.npz"
    checkpoint_save(p,sim.scenario,sim.state,sim.rng.bit_generator.state)
    cfg,s,rng=checkpoint_load(p)
    assert s.loans[0].borrower_legal_id==0
    assert Simulation(cfg,state=s,rng_state=rng).step().metrics==sim.step().metrics

def test_invalid_active_mapping_rejected():
    sim=Simulation(legal())
    sim.state.firm_registry.active_ids[0]=1
    with pytest.raises(ValueError,match="mapping"):
        sim.step()
