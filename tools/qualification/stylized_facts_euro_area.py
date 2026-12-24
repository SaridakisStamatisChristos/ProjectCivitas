"""R5: business-cycle and micro stylized-facts battery on the euro-area genesis.

Runs the calibrated economy for a long horizon on several seeds, discards a
warmup, and reports per seed:

* the reality-gap targets and the five business-cycle facts (R5.1);
* micro facts: skewness of firm employment, firm exits, wealth Gini path (R5.2);
* the same battery with a mechanism removed (R5.3 ablation): the R2 consumption
  rule off (legacy fixed-probability demand) and bank credit off. A fact that
  still holds with its mechanism removed may hold by construction.

A violated fact is a finding. Nothing is tuned here.
"""
import argparse
import json
import time
from dataclasses import replace
from pathlib import Path
from statistics import fmean, pstdev

from civitas.engine import Simulation
from civitas.euro_area_genesis import scenario
from civitas.experiments import atomic_json
from civitas.reality_gap import report

CHECKS = ('money_discrepancy_cents', 'goods_discrepancy_units', 'loan_discrepancy_cents', 'resource_discrepancy_units')


def skewness(xs):
    s = pstdev(xs)
    if s == 0:
        return None
    m = fmean(xs)
    return fmean(((x - m) / s) ** 3 for x in xs)


def run(c, warmup):
    s = Simulation(c)
    periods, sizes, started = [], [], time.perf_counter()
    for _ in range(c.steps):
        m = s.step().metrics
        if any(m.get(k, 0) for k in CHECKS):
            raise AssertionError("accounting discrepancy")
        periods.append(m)
        sizes.append([r["hired"] for r in m.get("business_cycle_plans", {}).values()])
    rep = report(periods, warmup=warmup, scenario=c)
    post = sizes[warmup:]
    skews = [skewness(row) for row in post if len(row) > 2]
    skews = [x for x in skews if x is not None]
    return dict(counts=rep["counts"], data_moments=rep["data_moments"], targets={k: dict(model=v["model"], target=v["target"], status=v["status"])
                                              for k, v in rep["targets"].items()},
                facts=rep["stylized_facts"],
                micro=dict(mean_firm_employment_skewness=fmean(skews) if skews else None,
                           firm_exits=periods[-1].get("legal_firms_closed_total"),
                           wealth_gini_start=periods[warmup]["modeled_net_worth_gini"],
                           wealth_gini_end=periods[-1]["modeled_net_worth_gini"]),
                unemployment_path=[m["total_unemployed"] / m["labor_force"] for m in periods],
                seconds=round(time.perf_counter() - started, 1))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--calibration", type=Path)
    p.add_argument("--seeds", type=int, nargs="+", default=[401, 402, 403])
    p.add_argument("--households", type=int, default=1000)
    p.add_argument("--firms-per-sector", type=int, default=8)
    p.add_argument("--steps", type=int, default=80)
    p.add_argument("--warmup", type=int, default=20)
    p.add_argument("--ablations", action="store_true")
    a = p.parse_args()
    params = json.loads(a.calibration.read_text())["best"] if a.calibration else None
    out = dict(schema_version=1, params=params, households=a.households, firms_per_sector=a.firms_per_sector,
               steps=a.steps, warmup=a.warmup, runs={})
    if a.output.exists():  # resume: keep finished runs with identical settings
        old = json.loads(a.output.read_text())
        if all(old.get(k) == out[k] for k in ("params", "households", "firms_per_sector", "steps", "warmup")):
            out["runs"] = old["runs"]
    for seed in a.seeds:
        c = scenario(seed=seed, households=a.households, firms_per_sector=a.firms_per_sector, steps=a.steps, params=params)
        variants = {"calibrated": c}
        if a.ablations:
            variants["no_consumption_rule"] = scenario(seed=seed, households=a.households, firms_per_sector=a.firms_per_sector,
                                                       steps=a.steps, params=params, consumption_rule=False)
            # The engine requires a positive per-firm limit; 1 cent switches new credit off in practice.
            variants["no_new_credit"] = replace(c, credit_max_principal_per_firm_cents=1)
        for name, v in variants.items():
            if f"{seed}:{name}" in out["runs"]:
                continue
            try:
                out["runs"][f"{seed}:{name}"] = run(v, a.warmup)
            except Exception as exc:
                out["runs"][f"{seed}:{name}"] = dict(error=f"{type(exc).__name__}: {exc}")
            atomic_json(a.output, out)
    print(json.dumps({k: (v.get("facts") and {f: x["status"] for f, x in v["facts"].items()}) or v.get("error")
                      for k, v in out["runs"].items()}, indent=1))
