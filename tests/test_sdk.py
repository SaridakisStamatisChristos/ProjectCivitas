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


def _reseal_artifacts(path, *names):
    from civitas.experiments import atomic_json, read_json, sealed, unseal
    manifest = unseal(read_json(path / "run-manifest.json"))
    for name in names:
        manifest["files"][name] = sdk._file_hash(path / name)
    atomic_json(path / "run-manifest.json", sealed(manifest))
    # Demonstrate that manifest consistency alone cannot detect this change.
    assert sdk.inspect_run(path)["current_runtime_matches"]


@pytest.mark.parametrize("attack", ["value", "header", "missing-row", "extra-row"])
def test_resealed_metrics_csv_rejected(tmp_path, attack):
    import csv
    root = tmp_path / "run"
    sdk.run(Scenario(name="csv-integrity", population=20, steps=2), root)
    assert sdk.audit_run(root)["exact_replay"]
    path = root / "metrics.csv"
    with path.open(newline="", encoding="utf-8") as stream:
        rows = list(csv.reader(stream))
    if attack == "value":
        column = rows[0].index("employed")
        rows[1][column] = str(int(rows[1][column]) + 123)
    elif attack == "header":
        rows[0][rows[0].index("employed")] = "forged_employed"
    elif attack == "missing-row":
        rows.pop()
    else:
        rows.append(rows[-1][:])
    with path.open("w", newline="", encoding="utf-8") as stream:
        csv.writer(stream).writerows(rows)
    _reseal_artifacts(root, "metrics.csv")
    with pytest.raises(ValueError, match=r"replay metrics.csv mismatch"):
        sdk.audit_run(root)


def test_resealed_metadata_last_metrics_rejected(tmp_path):
    root = tmp_path / "run"
    sdk.run(Scenario(name="metadata-integrity", population=20, steps=2), root)
    path = root / "metadata.json"
    meta = json.loads(path.read_text(encoding="utf-8"))
    meta["last_metrics"]["employed"] += 123
    path.write_text(json.dumps(meta), encoding="utf-8")
    _reseal_artifacts(root, "metadata.json")
    with pytest.raises(ValueError, match="replay metadata mismatch"):
        sdk.audit_run(root)


@pytest.mark.parametrize("attack", ["steps", "extra-row", "metadata", "schema"])
def test_resealed_sqlite_rejected(tmp_path, attack):
    import sqlite3
    from contextlib import closing
    root = tmp_path / "run"
    sdk.run(Scenario(name="sqlite-integrity", population=20, steps=2), root)
    path = root / "experiments.sqlite3"
    with closing(sqlite3.connect(path)) as db, db:
        if attack == "steps":
            db.execute("UPDATE runs SET steps=999")
        elif attack == "extra-row":
            db.execute("INSERT INTO runs SELECT 2,scenario,seed,config_sha256,"
                       "model_version,steps,elapsed_seconds,metadata_json FROM runs")
        elif attack == "metadata":
            db.execute("UPDATE runs SET metadata_json='{}'")
        else:
            db.execute("CREATE TABLE forged (value TEXT)")
    _reseal_artifacts(root, "experiments.sqlite3")
    with pytest.raises(ValueError, match="replay SQLite"):
        sdk.audit_run(root)


def test_replay_accepts_consistent_wall_time_telemetry(tmp_path):
    import sqlite3
    from contextlib import closing
    from civitas.persistence import canonical_json
    root = tmp_path / "run"
    sdk.run(Scenario(name="telemetry", population=20, steps=2), root)
    path = root / "metadata.json"
    meta = json.loads(path.read_text(encoding="utf-8"))
    meta["elapsed_wall_seconds"] = 123.5
    path.write_text(json.dumps(meta), encoding="utf-8")
    with closing(sqlite3.connect(root / "experiments.sqlite3")) as db, db:
        db.execute("UPDATE runs SET elapsed_seconds=?, metadata_json=?",
                   (123.5, canonical_json(meta)))
    _reseal_artifacts(root, "metadata.json", "experiments.sqlite3")
    assert sdk.audit_run(root)["exact_replay"]
