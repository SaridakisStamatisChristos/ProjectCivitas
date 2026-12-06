from dataclasses import replace
from research.run_financial_systems import configuration,anchor,inject,run
from civitas.engine import Simulation
from civitas.persistence import checkpoint_save,checkpoint_load
import pytest

def test_three_financial_modes_combined_network_and_fiscal():
    rows=[run(1,mode,"stress",1000,8) for mode in ("no_credit","direct","bank")]
    assert len({r["initial_common_sha256"] for r in rows})==1
    assert rows[0]["totals"]["principal_defaults"]==0
    assert rows[1]["totals"]["principal_defaults"]>0
    assert rows[2]["totals"]["principal_defaults"]>0
    assert all(r["totals"]["fiscal_issued"]==5000 for r in rows)

def test_fixed_contract_terms_under_new_rate_shock_and_full_checkpoint(tmp_path):
    c=configuration(2,"bank","stress",1000,8);s,_=anchor(c)
    s.step();old=inject(s,1000,False)["ids"];s.step()
    new=inject(s,1000,False)["ids"]
    assert {l.rate_bps for l in s.state.loans if l.instrument_id in old}=={100}
    assert {l.rate_bps for l in s.state.loans if l.instrument_id in new}=={2000}
    p=tmp_path/"combined.npz";checkpoint_save(p,c,s.state,s.rng.bit_generator.state)
    cfg,st,rng=checkpoint_load(p)
    resumed=Simulation(cfg,state=st,rng_state=rng)
    assert s.step().metrics==resumed.step().metrics
    assert s.state.bank.to_dict()==resumed.state.bank.to_dict()
    assert s.state.fiscal.to_dict()==resumed.state.fiscal.to_dict()

def test_shock_fields_must_be_paired():
    c=configuration(1,"direct","control")
    with pytest.raises(ValueError):replace(c,credit_rate_shock_step=2).validate()
