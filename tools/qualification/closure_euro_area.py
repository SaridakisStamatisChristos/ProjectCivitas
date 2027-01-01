"""Matched evidence for the closure rules: long runs and one-rule-removed ablations.

Every run, including a failed one, is kept. Targets are a diagnostic, not a goal
the engine is pushed towards. Example:

    python tools/qualification/closure_euro_area.py --seeds 201 202 --steps 100 \
        --output results/closure.json
    python tools/qualification/closure_euro_area.py --ablations --steps 60 ...
"""
import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from statistics import fmean

from civitas.engine import Simulation
from civitas.euro_area_genesis import CLOSURE_RULES, scenario
from civitas.experiments import atomic_json
from civitas.reality_gap import report

CHECKS = ('money_discrepancy_cents', 'goods_discrepancy_units', 'loan_discrepancy_cents', 'resource_discrepancy_units')


# Large per-household and per-bond lists the report does not read; dropping them saves memory.
DROP = ('macro_chronology', 'fiscal_tax_decisions', 'fiscal_benefit_decisions', 'sovereign_market', 'firm_quote_decisions',
        'business_cycle_funded_unmet')
HISTORY = 25  # quarters between full journal replays; the final replay covers the whole run


def run(job):
    name, closure, seed, households, steps, warmup, firms, quick = job
    c = scenario(seed=seed, households=households, firms_per_sector=firms, steps=steps, closure=closure)
    s, metrics, path, error = Simulation(c, history_audit_every=HISTORY, audit_every=HISTORY if quick else 1), [], [], None
    for _ in range(steps):
        try:
            m = s.step().metrics
            if any(m.get(k, 0) for k in CHECKS):
                raise AssertionError("accounting discrepancy")
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            break
        metrics.append({k: v for k, v in m.items() if k not in DROP})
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
    p.add_argument("--firms", type=int, default=20, help="companies per industry")
    p.add_argument("--variants", type=json.loads, default={}, help='JSON, e.g. {"no_accidents": {"accidents": null}}')
    p.add_argument("--steps", type=int, default=100)
    p.add_argument("--quick", action="store_true", help="audit every 25 quarters only: same results, for trying ideas")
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
    variants.update(a.variants)
    jobs = [(n, v, s, a.households, a.steps, a.warmup, a.firms, a.quick) for n, v in variants.items() for s in a.seeds]
    with ProcessPoolExecutor(a.workers, max_tasks_per_child=1) as pool:
        runs = list(pool.map(run, jobs))
    atomic_json(a.output, dict(schema_version=1, households=a.households, firms_per_sector=a.firms, audited_every_quarter=not a.quick, steps=a.steps, warmup=a.warmup,
                               rules=CLOSURE_RULES, runs=runs))
    for r in runs:
        print(r["name"], r["seed"], r["completed"], r["error"] or "", round(r.get("mean_unemployment", float("nan")), 3),
              round(r.get("last10_unemployment", float("nan")), 3),
              sum(t["status"] == "inside" for t in r.get("targets", {}).values()))
