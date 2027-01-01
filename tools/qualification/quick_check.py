"""First look at an idea, in minutes: short unaudited runs of the closed economy.

    python tools/qualification/quick_check.py
    python tools/qualification/quick_check.py --closure '{"price_elasticity": 5}'

Uses development seeds, so it can reject an idea but never confirm one. Evidence still needs
closure_euro_area.py, energy_2022_euro_area.py and rate_shock_euro_area.py on new seeds, audited.
"""
import argparse
import json
import time
from concurrent.futures import ProcessPoolExecutor
from statistics import fmean

from closure_euro_area import run

if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--closure", type=json.loads, default=None, help="rule overrides as JSON, compared with the current rules")
    p.add_argument("--seeds", type=int, nargs="+", default=[211, 203])
    p.add_argument("--steps", type=int, default=48)
    p.add_argument("--households", type=int, default=400)
    p.add_argument("--firms", type=int, default=20)
    p.add_argument("--workers", type=int, default=2)
    a = p.parse_args()
    variants = {"current": True} if a.closure is None else {"current": True, "idea": a.closure}
    began = time.time()
    with ProcessPoolExecutor(a.workers, max_tasks_per_child=1) as pool:
        runs = list(pool.map(run, [(n, v, s, a.households, a.steps, 8, a.firms, True) for s in a.seeds for n, v in variants.items()]))
    for r in sorted(runs, key=lambda r: r["name"]):
        u = [x["unemployment"] for x in r["path"]]
        t = r.get("targets", {})
        print(f"{r['name']:8s} seed {r['seed']}: unemployment " + " ".join(f"{100 * fmean(u[i:i + 8]):.1f}" for i in range(0, len(u), 8))
              + f" max {100 * max(u):.1f}% | failures {r.get('firm_exits')} | targets {sum(x['status'] == 'inside' for x in t.values())}"
              f"/{sum(x['model'] is not None for x in t.values())}, outside: {[k for k, x in t.items() if x['status'] == 'outside']} {r['error'] or ''}")
    print(f"{time.time() - began:.0f} seconds")
