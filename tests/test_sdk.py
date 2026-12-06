import json
from dataclasses import replace
from pathlib import Path

import pytest

from civitas import sdk
from civitas.cli import main
from civitas.model import Scenario

def test_sdk_run_replay_resume_and_export(tmp_path):
    c=Scenario(name="sdk",population=20,steps=2)
    a,b=tmp_path/"a",tmp_path/"b"
    sdk.run(c,a,audit_ledger=True)
    info=sdk.inspect_run(a)
    assert len(info["observations"])==2
    assert sdk.audit_run(a)["transaction_trace"] is True
    sdk.resume(a/"checkpoint.npz",b,steps=2)
    assert sdk.audit_run(b)["exact_replay"] is True
    assert [r["step"] for r in sdk.inspect_run(b)["observations"]]==[3,4]
    dest=sdk.export_run(a,tmp_path/"observations.json")
    assert json.loads(dest.read_text())==info["observations"]
    assert sdk.export_run(a,tmp_path/"observations.csv").is_file()
    assert sdk.compare_runs(a,a,"production_units")["periods"][0]["delta"]==0
    with pytest.raises(ValueError,match="overlapping"):
        sdk.compare_runs(a,b,"production_units")
    with pytest.raises(ValueError,match="new or empty"):
        sdk.run(c,a)
    (a/"observations.json").write_text("[]")
    with pytest.raises(ValueError,match="checksum"):
        sdk.inspect_run(a)

def test_cli_source_bound_suite(tmp_path):
    c=Scenario(name="suite",population=20,steps=1)
    p=tmp_path/"plan.json"
    p.write_text(json.dumps({"schema_version":1,"base":c.to_dict(),"seeds":[1,2]}))
    root=tmp_path/"suite"
    args=["suite","--plan",str(p),"--output",str(root)]
    assert main(args+["--max-new-cells","1"])==0
    assert len(list((root/"cells").glob("*.json")))==1
    assert main(args)==0
    assert main(["verify","--suite",str(root)])==0
    assert sdk.verify_suite(root)["simulations"]==2

def test_cli_workstation_commands(tmp_path):
    c=Scenario(name="cli",population=20,steps=1)
    p=tmp_path/"scenario.json"
    p.write_text(json.dumps(c.to_dict()))
    root=tmp_path/"run"
    assert main(["validate","--scenario",str(p)])==0
    assert main(["run","--scenario",str(p),"--output",str(root)])==0
    for cmd in ("inspect","audit"):
        assert main([cmd,"--run",str(root)])==0
    assert main(["compare","--left",str(root),"--right",str(root),"--metric","employment_rate"])==0
    assert main(["export","--run",str(root),"--output",str(tmp_path/"export.csv")])==0

def test_zero_period_and_undefined_observation(tmp_path):
    c=Scenario(name="zero",population=20,steps=1,labor_participation=0)
    root=tmp_path/"zero"
    sdk.run(c,root,steps=0)
    assert sdk.inspect_run(root)["observations"]==[]
    assert sdk.audit_run(root)["periods"]==0
    root=tmp_path/"no-labor"
    sdk.run(c,root)
    assert sdk.inspect_run(root)["observations"][0]["unemployment_rate"] is None


def test_resealed_event_log_rejected_by_exact_replay(tmp_path):
    from civitas.experiments import atomic_json,read_json,sealed,unseal
    path=tmp_path/"run";sdk.run(Scenario(name="event-integrity",population=20,steps=2),path)
    manifest=unseal(read_json(path/"run-manifest.json"))
    log=path/"journals.jsonl";log.write_text('{}\n',encoding="utf-8")
    manifest["files"][log.name]=sdk._file_hash(log)
    atomic_json(path/"run-manifest.json",sealed(manifest))
    assert sdk.inspect_run(path)["current_runtime_matches"]
    with pytest.raises(ValueError,match="replay event stream mismatch"):
        sdk.audit_run(path)
