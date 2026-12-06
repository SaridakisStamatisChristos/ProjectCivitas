"""Read-only restoration and re-execution of selected retained evidence.

Historical inputs are never overwritten. An observed difference is reported,
not silently replaced or falsely described as exact replication.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import platform
import subprocess
import sys
import tarfile
import tempfile
import time
import numpy as np
from civitas.engine import Simulation
from civitas.model import Scenario
from research.restore_credit_pathways import restore
from research.run_firm_lifecycle import aggregate, save_seed

ROOT = Path(__file__).resolve().parents[2]

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def restore_lifecycle(archive, target):
    allowed = {"summary.json"}
    for seed in range(1, 13):
        allowed.update((f"seed_{seed:03d}.json", f"seed_{seed:03d}.sha256"))
    seen = set()
    target.mkdir()
    with tarfile.open(archive, "r:xz") as tar:
        for member in tar:
            name = PurePosixPath(member.name)
            if member.isdir():
                continue
            if (not member.isfile() or name.is_absolute() or ".." in name.parts
                    or name.name not in allowed or name.name in seen
                    or member.size > 16 * 1024 * 1024):
                raise ValueError(f"unexpected archive member {member.name}")
            stream = tar.extractfile(member)
            if stream is None:
                raise ValueError("unreadable archive member")
            with stream:
                (target / name.name).write_bytes(stream.read())
            seen.add(name.name)
    if not allowed - {"summary.json"} <= seen:
        raise ValueError("missing lifecycle seed shard or digest")
    return aggregate(target, 12)

def compare_shards(old, new):
    cases = []
    for seed in range(1, 4):
        name = f"seed_{seed:03d}.json"
        a, b = [json.loads((folder / name).read_text(encoding="utf-8")) for folder in (old, new)]
        mismatches = []
        cells = 0
        for arm_id, (ar, br) in enumerate(zip(a["arms"], b["arms"], strict=True)):
            for idx, (ap, bp) in enumerate(zip(ar["per_period"], br["per_period"], strict=True)):
                for key, value in ap.items():
                    cells += 1
                    if bp.get(key) != value:
                        mismatches.append({"arm":arm_id,"period":idx+1,"metric":key,"historical":value,"current":bp.get(key)})
        cases.append({"seed":seed,"cells_compared":cells,"mismatch_count":len(mismatches),
                      "first_differences":mismatches[:20],
                      "historical_sha256":digest(old/name),"current_sha256":digest(new/name)})
    return cases

def benchmark(n, periods):
    import resource
    c = Scenario(name="a5_cpu_reference", population=n, steps=periods, seed=7)
    start = time.perf_counter()
    sim = Simulation(c)
    initial_seconds = time.perf_counter() - start
    arrays = [v for v in vars(sim.state).values() if isinstance(v, np.ndarray)]
    arrays.extend(sim.state.firm_owner_households)
    start = time.perf_counter()
    rows = sim.run(periods)
    elapsed = time.perf_counter() - start
    keys = ("money_discrepancy_cents","resource_discrepancy_units","goods_discrepancy_units","capital_discrepancy_units")
    worst = {k:max(abs(row.metrics[k]) for row in rows) for k in keys}
    if any(worst.values()):
        raise AssertionError(worst)
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return {"agents":n,"periods":periods,"seed":7,"initialization_seconds":initial_seconds,
            "wall_seconds":elapsed,"state_array_bytes":sum(a.nbytes for a in arrays),
            "peak_process_rss_bytes":rss*(1 if sys.platform=="darwin" else 1024),
            "max_discrepancies":worst}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--bench", nargs=2, type=int)
    args = parser.parse_args()
    if args.bench:
        print(json.dumps(benchmark(*args.bench), allow_nan=False))
        return
    if args.output is None:
        parser.error("--output required")
    report = {"sha":subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip(),
              "python":platform.python_version(),"numpy":np.__version__,"platform":platform.platform(),
              "historical_source":"bce28963e5555df2d96986e22ae5d16e93a747cc",
              "scope":"synthetic model reproducibility, not empirical validation"}
    cpuinfo = Path("/proc/cpuinfo")
    if cpuinfo.exists():
        report["cpu"] = next((line.split(":",1)[1].strip() for line in cpuinfo.read_text().splitlines() if line.startswith("model name")),platform.processor())
    args.output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as temp:
        dest=Path(temp)
        credit=ROOT/"research/v02_credit_pathways_10000"
        result=restore(credit,dest/"credit")
        report["credit_archive"]={"restored":result["restored"],"summary_sha256":digest(credit/"summary.json")}
        archive=ROOT/"research/v02_firm_lifecycle_12seed_raw.tar.xz"
        historical=restore_lifecycle(archive,dest/"lifecycle")
        original=json.loads((ROOT/"research/v02_firm_lifecycle_12seed/summary.json").read_text())
        if original != historical:
            raise AssertionError("archived lifecycle summary not reproduced")
        report["lifecycle_archive"]={"sha256":digest(archive),"aggregate":historical}
        current=args.output/"lifecycle-current"
        for seed in range(1,4):
            save_seed(seed,current)
        report["replicated_lifecycle"]={"aggregate":aggregate(current,3),
              "comparison":compare_shards(dest/"lifecycle",current)}
    report["benchmarks"]=[]
    for n,steps in [(10000,24),(100000,3)]:
        raw=subprocess.check_output([sys.executable,"-m","tools.qualification.research_baseline","--bench",str(n),str(steps)],text=True,cwd=ROOT)
        report["benchmarks"].append(json.loads(raw))
    result=json.dumps(report,indent=2,allow_nan=False)+"\n"
    (args.output/"report.json").write_text(result,encoding="utf-8")
    print(result)

if __name__=="__main__":
    main()
