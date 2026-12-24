"""R4: calibrate the declared free parameters of the euro-area genesis.

Method of simulated moments, honestly scoped:

* Only ``euro_area_genesis.FREE_PARAMETERS`` move, only inside their bounds.
* Moments and weights are declared below before any run; they never change to
  make a candidate look better.
* Candidates: the defaults plus a seeded Latin-hypercube sample.
* Fit on TRAIN seeds; the chosen candidate is then evaluated on HOLDOUT seeds
  never used in the search. These are different random draws of the same
  synthetic economy, not out-of-sample real data: a real-data holdout needs
  time-series fixtures (R1.1) that are not yet in the repository.
* Every candidate, including failures and accounting errors, is kept.
"""
import argparse
import json
import math
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from civitas.engine import Simulation
from civitas.euro_area_genesis import FREE_PARAMETERS, scenario
from civitas.experiments import atomic_json
from civitas.reality_gap import report

# Version 2 (declared 2026-12-24 before its runs). Version 1 used the first six
# moments only; it was superseded because genesis changed (banks now hold only the
# sourced MFI share of debt and deficits are financed quarterly), which made fiscal
# solvency a binding constraint that the fit must see.
# Version 3 (declared 2026-12-24 before its runs): genesis gained per-sector
# capital, scaled bank capital and credit, income smoothing and social transfers,
# so corporate debt became a modelled outcome and joins the moments.
CALIBRATION_VERSION = 3
MOMENTS = {  # name: weight
    "unemployment_rate": 3.0,
    "consumption_share_of_absorption": 1.0,
    "government_consumption_share_of_absorption": 1.0,
    "investment_share_of_absorption": 1.0,
    "household_gross_saving_rate": 1.0,
    "annual_consumer_inflation": 1.0,
    "government_revenue_share": 1.0,
    "government_balance_share": 1.0,
    "nfc_debt_to_annual_output": 1.0,
}
UNDEFINED_PENALTY = 4.0  # per moment, in band-half-width units squared
TRAIN, HOLDOUT = (101, 102), (201, 202, 203)
CHECKS = ('money_discrepancy_cents', 'goods_discrepancy_units', 'loan_discrepancy_cents', 'resource_discrepancy_units')


def loss(rep):
    total, parts = 0.0, {}
    for name, weight in MOMENTS.items():
        row = rep["targets"][name]
        lo, hi = row["band"]
        if row["model"] is None:
            parts[name] = UNDEFINED_PENALTY
        else:
            parts[name] = ((row["model"] - row["target"]) / ((hi - lo) / 2)) ** 2
        total += weight * parts[name]
    return total, parts


def evaluate(job):
    params, seed, households, steps, warmup = job
    started = time.perf_counter()
    try:
        c = scenario(seed=seed, households=households, firms_per_sector=5, steps=steps, params=params)
        s = Simulation(c)
        periods = []
        for _ in range(steps):
            m = s.step().metrics
            if any(m.get(k, 0) for k in CHECKS):
                raise AssertionError("accounting discrepancy")
            periods.append(m)
        rep = report(periods, warmup=warmup, scenario=c)
        value, parts = loss(rep)
        return dict(params=params, seed=seed, status="ok", loss=value, parts=parts,
                    moments={k: rep["targets"][k]["model"] for k in rep["targets"]},
                    counts=rep["counts"], facts={k: v["status"] for k, v in rep["stylized_facts"].items()},
                    seconds=round(time.perf_counter() - started, 1))
    except Exception as exc:  # retained, never dropped
        return dict(params=params, seed=seed, status="error", error=f"{type(exc).__name__}: {exc}",
                    seconds=round(time.perf_counter() - started, 1))


def cached_map(pool, jobs, cache):
    """Map jobs, appending each result to a JSON-lines cache and reusing it on restart."""
    done = {}
    if cache is not None and cache.exists():
        for line in cache.read_text().splitlines():
            r = json.loads(line)
            done[json.dumps([r["params"], r["seed"]], sort_keys=True)] = r
    todo = [j for j in jobs if json.dumps([j[0], j[1]], sort_keys=True) not in done]
    for r in pool.map(evaluate, todo):
        done[json.dumps([r["params"], r["seed"]], sort_keys=True)] = r
        if cache is not None:
            with cache.open("a") as handle:
                handle.write(json.dumps(r, sort_keys=True) + "\n")
    return [done[json.dumps([j[0], j[1]], sort_keys=True)] for j in jobs]


def candidates(n, seed=2026):
    rng = np.random.default_rng(seed)
    names = sorted(FREE_PARAMETERS)
    out = [{k: FREE_PARAMETERS[k][0] for k in names}]
    strata = [rng.permutation(n) for _ in names]
    for i in range(n):
        row = {}
        for j, k in enumerate(names):
            _, lo, hi, _ = FREE_PARAMETERS[k]
            u = (strata[j][i] + rng.random()) / n
            v = lo + u * (hi - lo)
            row[k] = int(round(float(v))) if isinstance(FREE_PARAMETERS[k][0], int) else round(float(v), 3)
        out.append(row)
    return out


def mean_loss(rows):
    """Mean training loss; None when any seed failed (a failed run never ranks first)."""
    ok = [r for r in rows if r["status"] == "ok"]
    return None if len(ok) < len(rows) or not ok else sum(r["loss"] for r in ok) / len(ok)


def rank_key(i, by_candidate):
    v = mean_loss(by_candidate[i])
    return (v is None, math.inf if v is None else v)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--candidates", type=int, default=16)
    p.add_argument("--households", type=int, default=400)
    p.add_argument("--steps", type=int, default=28)
    p.add_argument("--warmup", type=int, default=8)
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--cache", type=Path, help="JSON-lines cache of finished evaluations (resumable)")
    a = p.parse_args()
    cands = candidates(a.candidates)
    jobs = [(c, s, a.households, a.steps, a.warmup) for c in cands for s in TRAIN]
    with ProcessPoolExecutor(a.workers) as pool:
        train = cached_map(pool, jobs, a.cache)
    by_candidate = [[r for r in train if r["params"] == c] for c in cands]
    scored = sorted(range(len(cands)), key=lambda i: rank_key(i, by_candidate))
    best = cands[scored[0]]
    with ProcessPoolExecutor(a.workers) as pool:
        holdout = cached_map(pool, [(best, s, a.households, a.steps, a.warmup) for s in HOLDOUT], a.cache)
        default_holdout = cached_map(pool, [(cands[0], s, a.households, a.steps, a.warmup) for s in HOLDOUT], a.cache)
    result = dict(schema_version=1, calibration_version=CALIBRATION_VERSION, method=__doc__.strip(), moments=MOMENTS, undefined_penalty=UNDEFINED_PENALTY,
                  train_seeds=TRAIN, holdout_seeds=HOLDOUT, households=a.households, steps=a.steps, warmup=a.warmup,
                  free_parameters={k: dict(default=v[0], low=v[1], high=v[2], meaning=v[3]) for k, v in FREE_PARAMETERS.items()},
                  ranking=[dict(params=cands[i], train_mean_loss=mean_loss(by_candidate[i])) for i in scored],
                  best=best, best_train_mean_loss=mean_loss(by_candidate[scored[0]]),
                  best_holdout_mean_loss=mean_loss(holdout), default_holdout_mean_loss=mean_loss(default_holdout),
                  train=train, holdout=holdout, default_holdout=default_holdout,
                  limitations="Synthetic holdout (new seeds of the same model), not real out-of-sample data. "
                              "Small economy for search speed. Loss is a diagnostic distance, not a likelihood.")
    atomic_json(a.output, result)
    print(json.dumps(dict(best=best, train=result["best_train_mean_loss"], holdout=result["best_holdout_mean_loss"],
                          default_holdout=result["default_holdout_mean_loss"]), indent=1))
