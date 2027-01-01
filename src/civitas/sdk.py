"""Public local-first SDK. Legacy artifact formats remain readable by their original tools."""
from __future__ import annotations

import csv
from contextlib import closing
from dataclasses import replace
import hashlib
import json
import math
import sqlite3
from pathlib import Path
import tempfile
import time
from typing import Any
import zipfile

from civitas.engine import Simulation
from civitas.model import Scenario
from civitas.persistence import checkpoint_load, checkpoint_save, config_digest, save_run
from civitas.experiments import (atomic_json, canonical, compile_plan, digest,
    observe, read_json, run_suite, runtime, sealed, unseal, verify_suite)
from civitas.world_genesis import verify_world, write_world

__all__ = ["Scenario", "validate_scenario", "run", "resume", "run_suite",
           "verify_suite", "write_world", "verify_world", "inspect_run",
           "audit_run", "compare_runs", "export_run", "observatory"]

def validate_scenario(value: Scenario | dict | str | Path) -> Scenario:
    """Validate an editable scenario without executing the simulation."""
    if isinstance(value, Scenario):
        scenario = value
    elif isinstance(value, dict):
        scenario = Scenario.from_dict(value)
    else:
        scenario = Scenario.from_dict(read_json(Path(value)))
    scenario.validate()
    return scenario

def _file_hash(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()

def _checkpoint_content(path: Path) -> dict[str, str]:
    # Validate archive before reading it; compare decompressed members rather
    # than ZIP compression metadata or a partial state fingerprint.
    checkpoint_load(path)
    with zipfile.ZipFile(path) as archive:
        return {name: hashlib.sha256(archive.read(name)).hexdigest()
                for name in archive.namelist()}

def execute(sim: Simulation, steps: int, output: str | Path) -> dict[str, Any]:
    """Publish a complete run directory or leave the output untouched.

    Output directories must be new or empty; use a different directory for
    continuation. A single writer must own the output path.
    """
    if type(steps) is not int or steps < 0:
        raise ValueError("steps must be a nonnegative integer")
    target = Path(output)
    if target.is_symlink() or (target.exists() and
            (not target.is_dir() or any(target.iterdir()))):
        raise ValueError("run output must be a new or empty directory")
    target.parent.mkdir(parents=True, exist_ok=True)
    start = sim.state.step
    with tempfile.TemporaryDirectory(prefix=".civitas-run-", dir=target.parent) as tmp:
        stage = Path(tmp) / "run"
        stage.mkdir()
        checkpoint_save(stage / "opening.npz", sim.scenario, sim.state,
                        sim.rng.bit_generator.state)
        clock = time.perf_counter()
        periods, rows = [], []
        for _ in range(steps):
            period = sim.step()
            periods.append(period)
            rows.append(observe(sim, period.metrics))
        metadata = save_run(stage, sim.scenario, periods, seed=sim.scenario.seed,
                            elapsed_seconds=time.perf_counter()-clock, initial_step=start)
        checkpoint_save(stage / "checkpoint.npz", sim.scenario, sim.state,
                        sim.rng.bit_generator.state)
        atomic_json(stage / "observations.json", rows)
        identity = dict(schema_version=1, config_sha256=config_digest(sim.scenario),
                        runtime=runtime(), initial_step=start, completed_steps=steps,
                        opening_sha256=digest(_checkpoint_content(stage/"opening.npz")))
        files = {p.name: _file_hash(p) for p in sorted(stage.iterdir()) if p.is_file()}
        manifest = dict(identity, run_id=digest(identity), files=files)
        atomic_json(stage / "run-manifest.json", sealed(manifest))
        inspect_run(stage)
        if target.exists():
            target.rmdir()  # refuses concurrent nonempty output
        stage.rename(target)
    return dict(metadata, run_id=manifest["run_id"], source_sha256=identity["runtime"]["source_sha256"])

def run(scenario: Scenario | dict | str | Path, output: str | Path, *,
        steps: int | None = None, seed: int | None = None,
        audit_ledger: bool = False) -> dict[str, Any]:
    c = validate_scenario(scenario)
    overrides = {}
    if seed is not None:
        overrides["seed"] = seed
    if audit_ledger:
        overrides["transaction_trace"] = True
    c = validate_scenario(replace(c, **overrides))
    return execute(Simulation(c), c.steps if steps is None else steps, output)

def resume(checkpoint: str | Path, output: str | Path, *, steps: int) -> dict[str, Any]:
    c, state, rng = checkpoint_load(checkpoint)
    return execute(Simulation(c, state=state, rng_state=rng), steps, output)

def inspect_run(directory: str | Path) -> dict[str, Any]:
    """Verify recorded artifact integrity, not authorship or empirical validity."""
    root = Path(directory)
    manifest = unseal(read_json(root/"run-manifest.json"))
    required = {"schema_version","config_sha256","runtime","initial_step",
                "completed_steps","opening_sha256","run_id","files"}
    if set(manifest) != required or type(manifest["schema_version"]) is not int or manifest["schema_version"] != 1:
        raise ValueError("unsupported run manifest")
    files = manifest["files"]
    mandatory = {"opening.npz","checkpoint.npz","config.json","metadata.json",
                 "observations.json","metrics.csv","journals.jsonl","experiments.sqlite3"}
    if not isinstance(files, dict) or not mandatory <= set(files):
        raise ValueError("missing required artifacts")
    for name, sha in files.items():
        if not isinstance(name,str) or not name or Path(name).name != name or "/" in name or "\\" in name or name in (".",".."):
            raise ValueError("unsafe artifact name")
        path = root/name
        if path.is_symlink() or not path.is_file() or _file_hash(path) != sha:
            raise ValueError("artifact checksum mismatch: "+name)
    identity = {k:v for k,v in manifest.items() if k not in ("run_id","files")}
    if digest(identity) != manifest["run_id"]:
        raise ValueError("run identity mismatch")
    c = validate_scenario(root/"config.json")
    metadata = read_json(root/"metadata.json")
    rows = read_json(root/"observations.json")
    start, count = manifest["initial_step"], manifest["completed_steps"]
    if type(start) is not int or type(count) is not int or min(start,count)<0:
        raise ValueError("invalid run horizon")
    if (config_digest(c) != manifest["config_sha256"] or
        metadata["config_sha256"] != manifest["config_sha256"] or
        metadata["initial_step"] != start or metadata["completed_steps"] != count or
        not isinstance(rows,list) or len(rows) != count or
        any(not isinstance(row,dict) or row.get("step") != start+i
            for i,row in enumerate(rows,1))):
        raise ValueError("run configuration or trajectory mismatch")
    # Historical artifacts may be inspected even when the executing software
    # differs. Current-source replay is a separate, stronger operation.
    return dict(manifest=manifest, metadata=metadata, scenario=c.to_dict(),
                observations=rows, current_runtime_matches=manifest["runtime"]==runtime())

def _audit_metadata(actual: dict, expected: dict) -> None:
    """Compare replay-derived metadata, excluding only environment/timing telemetry."""
    if not isinstance(actual, dict) or set(actual) != set(expected):
        raise ValueError("replay metadata field mismatch")
    elapsed = actual["elapsed_wall_seconds"]
    if (type(elapsed) not in (int, float) or not math.isfinite(elapsed)
            or elapsed < 0 or not isinstance(actual["platform"], str)):
        raise ValueError("invalid run metadata telemetry")
    ignored = {"elapsed_wall_seconds", "platform"}
    if canonical({k: v for k, v in actual.items() if k not in ignored}) != canonical(
            {k: v for k, v in expected.items() if k not in ignored}):
        raise ValueError("replay metadata mismatch")


def _audit_database(path: Path, reference: Path, metadata: dict) -> None:
    """Compare the logical run record, not SQLite page layout or wall time."""
    def record(file: Path):
        # Immutable, read-only snapshot of the manifested file; do not read WAL
        # sidecars or allow a supplied database to change its schema.
        uri = file.resolve().as_uri() + "?mode=ro&immutable=1"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            schema = db.execute(
                "SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name"
            ).fetchmany(2)
            if len(schema) != 1 or schema[0][:3] != ("table", "runs", "runs"):
                raise ValueError("replay SQLite schema mismatch")
            rows = db.execute(
                "SELECT run_id,scenario,seed,config_sha256,model_version,steps,"
                "elapsed_seconds,metadata_json FROM runs"
            ).fetchmany(2)
            if len(rows) != 1:
                raise ValueError("replay SQLite row count mismatch")
            return schema, rows[0]

    try:
        actual_schema, actual = record(path)
        expected_schema, expected = record(reference)
        if actual_schema != expected_schema or canonical(actual[:6]) != canonical(expected[:6]):
            raise ValueError("replay SQLite run record mismatch")
        if (type(actual[6]) not in (int, float) or not math.isfinite(actual[6])
                or actual[6] != metadata["elapsed_wall_seconds"]
                or not isinstance(actual[7], str)):
            raise ValueError("replay SQLite telemetry mismatch")
        # Require the database's metadata to agree with the already verified
        # JSON metadata, including telemetry; no SQLite byte equality assumed.
        from civitas.persistence import canonical_json
        if actual[7] != canonical_json(metadata):
            raise ValueError("replay SQLite metadata mismatch")
    except (sqlite3.Error, OverflowError) as exc:
        raise ValueError("invalid replay SQLite database") from exc


def audit_run(directory: str | Path) -> dict[str, Any]:
    """Replay from opening state and compare metrics, events and persisted state.

    Transaction-level independent engine auditors execute if transaction_trace
    was enabled in the original scenario; otherwise this is a replay audit only.
    """
    root = Path(directory)
    record = inspect_run(root)
    if not record["current_runtime_matches"]:
        raise ValueError("audit requires original source and runtime")
    c, state, rng = checkpoint_load(root/"opening.npz")
    m = record["manifest"]
    if (config_digest(c) != m["config_sha256"] or state.step != m["initial_step"]
            or digest(_checkpoint_content(root/"opening.npz")) != m["opening_sha256"]):
        raise ValueError("opening state mismatch")
    sim = Simulation(c,state=state,rng_state=rng)
    periods=[]
    for expected in record["observations"]:
        period=sim.step();periods.append(period)
        if canonical(observe(sim,period.metrics)) != canonical(expected):
            raise ValueError("replay discrepancy at period "+str(expected["step"]))
    with tempfile.TemporaryDirectory() as tmp:
        replay_root=Path(tmp)/"events"
        replay_metadata = save_run(
            replay_root, c, periods, seed=c.seed, elapsed_seconds=0.0,
            initial_step=m["initial_step"],
        )
        # CSV is generated from Period.metrics, not the derived observations.
        # Compare its complete canonical serialization, including the header.
        if _file_hash(replay_root / "metrics.csv") != _file_hash(root / "metrics.csv"):
            raise ValueError("replay metrics.csv mismatch")
        _audit_metadata(record["metadata"], replay_metadata)
        _audit_database(root / "experiments.sqlite3",
                        replay_root / "experiments.sqlite3", record["metadata"])
        expected_logs={p.name for p in replay_root.glob("*.jsonl")}
        if expected_logs!={name for name in m["files"] if name.endswith(".jsonl")}:
            raise ValueError("replay event stream set mismatch")
        for name in sorted(expected_logs):
            if (replay_root/name).read_text(encoding="utf-8")!=(root/name).read_text(encoding="utf-8"):
                raise ValueError("replay event stream mismatch: "+name)
        path=Path(tmp)/"end.npz"
        checkpoint_save(path,c,sim.state,sim.rng.bit_generator.state)
        if _checkpoint_content(path) != _checkpoint_content(root/"checkpoint.npz"):
            raise ValueError("final persisted state/RNG mismatch")
    return dict(run_id=m["run_id"], periods=m["completed_steps"],
                exact_replay=True, transaction_trace=c.transaction_trace,
                scope="model-internal replay, not empirical validation")

def compare_runs(left: str | Path, right: str | Path, metric: str) -> dict[str, Any]:
    """Compare scalar observations at common actual period numbers."""
    a,b=inspect_run(left),inspect_run(right)
    def series(record):
        rows=record["observations"]
        if not rows or any(metric not in r or (r[metric] is not None and
                         type(r[metric]) not in (int,float)) for r in rows):
            raise ValueError("metric must be a recorded scalar numeric series")
        return {r["step"]:r[metric] for r in rows}
    x,y=series(a),series(b)
    from civitas.visualization import metric_unit, require_common_reference
    scenarios = [Scenario.from_dict(r["scenario"]) for r in (a,b)]
    require_common_reference(scenarios,metric)
    units = [metric_unit(c,metric) for c in scenarios]
    if units[0] != units[1]:
        raise ValueError("incompatible measurement units")
    # Do not silently aggregate across distinct commodity unit definitions.
    for field in ("commodity_catalog","sectors"):
        if a["scenario"].get(field) != b["scenario"].get(field) and (
            metric.endswith("_units") or "price" in metric or "resource" in metric):
            raise ValueError("incompatible commodity/sector definitions")
    common=sorted(x.keys() & y.keys())
    if not common:
        raise ValueError("no overlapping periods")
    return dict(metric=metric,unit=units[0],left_id=a["manifest"]["run_id"],right_id=b["manifest"]["run_id"],
                left_config=a["manifest"]["config_sha256"],right_config=b["manifest"]["config_sha256"],
                periods=[dict(step=i,left=x[i],right=y[i],
                    delta=None if x[i] is None or y[i] is None else y[i]-x[i]) for i in common],
                limitation="Raw model values; no causal or empirical inference.")

def export_run(directory: str | Path, destination: str | Path) -> Path:
    """Export observed data to JSON or CSV, preserving missing versus zero."""
    rows=inspect_run(directory)["observations"]
    dest=Path(destination)
    if dest.exists():
        raise ValueError("export destination already exists")
    if dest.suffix.lower()==".json":
        atomic_json(dest,rows)
    elif dest.suffix.lower()==".csv":
        dest.parent.mkdir(parents=True,exist_ok=True)
        fields=list(dict.fromkeys(k for row in rows for k in row)) or ["step"]
        with dest.open("x",encoding="utf-8",newline="") as stream:
            writer=csv.DictWriter(stream,fieldnames=fields)
            writer.writeheader()
            writer.writerows({k:json.dumps(v,allow_nan=False) if isinstance(v,dict) else v
                              for k,v in row.items()} for row in rows)
    else:
        raise ValueError("export format must be .csv or .json")
    return dest


def observatory(directories, destination, *, figures=True):
    """Export observed cohorts, timelines, networks and comparative figures."""
    from civitas.observatory import export
    return export(directories,destination,figures=figures)
