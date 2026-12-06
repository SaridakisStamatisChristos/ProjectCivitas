"""Compare exact legacy metrics and replay from a real v0.1 checkpoint.

Run with two separate working trees and the same Python/NumPy runtime.
Only legacy metric keys are projected; new metrics may be added.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

PROBE = """
import json
import sys
from pathlib import Path
from civitas.engine import Simulation
from civitas.model import Scenario
from civitas.persistence import checkpoint_save, checkpoint_load
from dataclasses import replace
mode, scenario_path, seed, checkpoint = sys.argv[1:]
if mode == "restore":
    c, state, rng = checkpoint_load(checkpoint)
    sim = Simulation(c, state=state, rng_state=rng)
    rows = [p.metrics for p in sim.run(4)]
else:
    c = replace(Scenario.from_file(scenario_path), seed=int(seed))
    sim = Simulation(c)
    rows = [p.metrics for p in sim.run(4)]
    if mode == "legacy":
        checkpoint_save(checkpoint, c, sim.state, sim.rng.bit_generator.state)
    rows.extend(p.metrics for p in sim.run(4))
print(json.dumps(rows, sort_keys=True, allow_nan=False))
"""


def probe(root: Path, mode: str, scenario: Path, seed: int, checkpoint: Path):
    env = dict(os.environ, PYTHONPATH=str(root / "src"))
    result = subprocess.run(
        [sys.executable, "-c", PROBE, mode, str(scenario), str(seed), str(checkpoint)],
        cwd=root, env=env, text=True, capture_output=True, check=True,
    )
    return json.loads(result.stdout)


def compare(expected, observed, context):
    if len(expected) != len(observed):
        raise AssertionError(f"{context}: period count differs")
    for idx, (a, b) in enumerate(zip(expected, observed, strict=True)):
        for key, value in a.items():
            if key not in b or b[key] != value:
                raise AssertionError(f"{context} period {idx}: {key}: {value!r} != {b.get(key)!r}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--legacy", type=Path, required=True)
    parser.add_argument("--current", type=Path, default=Path("."))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    old, new = args.legacy.resolve(), args.current.resolve()
    cases = []
    with tempfile.TemporaryDirectory() as temp:
        for scenario in sorted((old / "scenarios").glob("*.json")):
            for seed in (7, 11, 13):
                checkpoint = Path(temp) / "legacy.npz"
                baseline = probe(old, "legacy", scenario, seed, checkpoint)
                actual = probe(new, "fresh", scenario, seed, checkpoint)
                restored = probe(new, "restore", scenario, seed, checkpoint)
                compare(baseline, actual, f"{scenario.name}/{seed}/fresh")
                compare(baseline[4:], restored, f"{scenario.name}/{seed}/restore")
                cases.append({
                    "scenario": scenario.name, "seed": seed,
                    "scenario_sha256": hashlib.sha256(scenario.read_bytes()).hexdigest(),
                    "checkpoint_sha256": hashlib.sha256(checkpoint.read_bytes()).hexdigest(),
                    "fresh_periods": len(actual), "restored_periods": len(restored),
                    "legacy_metric_cells": sum(len(row) for row in baseline),
                    "restored_metric_cells": sum(len(row) for row in baseline[4:]),
                })
    if not cases:
        raise RuntimeError("no legacy scenarios discovered")
    report = {
        "legacy_sha": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=old, text=True).strip(),
        "current_sha": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=new, text=True).strip(),
        "cases": cases, "status": "PASS",
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
