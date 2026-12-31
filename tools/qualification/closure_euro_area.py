"""Matched evidence for the closure rules: long runs and one-rule-removed ablations.

Every run, including a failed one, is kept. Targets are a diagnostic, not a goal
the engine is pushed towards. Example:

    python tools/qualification/closure_euro_area.py --seeds 201 202 --steps 100 \
        --output results/closure.json
    python tools/qualification/closure_euro_area.py --ablations --steps 60 ...
"""
import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from statistics import fmean

from civitas.engine import Simulation
from civitas.euro_area_genesis import CLOSURE_RULES, scenario
from civitas.experiments import atomic_json
from civitas.reality_gap import report

CHECKS = ('money_discrepancy_cents', 'goods_discrepancy_units', 'loan_discrepancy_cents', 'resource_discrepancy_units')


HISTORY = 25  # quarters between full journal replays; the final replay covers the whole run


def run(job):
    name, closure, seed, households, steps, warmup = job
    c = scenario(seed=seed, households=households, firms_per_sector=5, steps=steps, closure=closure)
    s, metrics, path, error = Simulation(c, history_audit_every=HISTORY), [], [], None
    for _ in range(steps):
        try:
            m = s.step().metrics
            if any(m.get(k, 0) for k in CHECKS):
                raise AssertionError("accounting discrepancy")
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            break
        metrics.append(m)
        path.append(dict(unemployment=m["total_unemployed"] / m["labor_force"],
                         government_units=m["government_final_consumption_units"],
                         mean_wage_offer=fmean(m["wage_market"]["offers"])))
    if error is None:
        s.verify_history()
    out = dict(name=name, seed=seed, completed=len(path), error=error, path=path)
    if len(path) > warmup:
        rep = report(metrics, warmup=warmup, scenario=c)
        out.update(targets={k: dict(model=v["model"], target=v["target"], status=v["status"]) for k, v in rep["targets"].items()},
                   facts={k: v["status"] for k, v in rep["stylized_facts"].items()},
                   cycle_moments=rep["data_moments"],
                   mean_unemployment=fmean(r["unemployment"] for r in path[warmup:]),
                   last10_unemployment=fmean(r["unemployment"] for r in path[-10:]),
                   quarters_without_government_purchases=sum(r["government_units"] == 0 for r in path),
                   firm_exits=metrics[-1].get("legal_firms_closed_total"))
    return out


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--seeds", type=int, nargs="+", default=[201, 202, 203, 204])
    p.add_argument("--households", type=int, default=400)
    p.add_argument("--steps", type=int, default=100)
    p.add_argument("--warmup", type=int, default=16)
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--ablations", action="store_true", help="also remove each rule once")
    p.add_argument("--original", action="store_true", help="also run the genesis without closure")
    a = p.parse_args()
    variants = {"closed": True}
    if a.original:
        variants["original"] = False
    if a.ablations:
        variants.update({f"without_{k}": {k: None} for k in CLOSURE_RULES})
    jobs = [(n, v, s, a.households, a.steps, a.warmup) for n, v in variants.items() for s in a.seeds]
    with ProcessPoolExecutor(a.workers) as pool:
        runs = list(pool.map(run, jobs))
    atomic_json(a.output, dict(schema_version=1, households=a.households, steps=a.steps, warmup=a.warmup,
                               rules=CLOSURE_RULES, runs=runs))
    for r in runs:
        print(r["name"], r["seed"], r["completed"], r["error"] or "", round(r.get("mean_unemployment", float("nan")), 3),
              round(r.get("last10_unemployment", float("nan")), 3),
              sum(t["status"] == "inside" for t in r.get("targets", {}).values()))
