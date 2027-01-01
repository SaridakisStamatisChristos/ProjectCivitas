"""R4.3: Morris elementary-effects screening of the euro-area free parameters.

For each of r random one-at-a-time trajectories through a p-level grid of the
declared parameter box, every parameter is moved once by Delta = p/(2(p-1)) of
its range. Reported per parameter and output: mu* (mean absolute elementary
effect, in output units per full parameter range) and sigma (spread, a sign of
interaction or nonlinearity). Seeds are fixed per trajectory so effects are
not seed noise. Screening only; not a variance decomposition.
"""
import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from statistics import fmean, pstdev

import numpy as np

from calibrate_euro_area import MOMENTS, evaluate
from civitas.euro_area_genesis import FREE_PARAMETERS
from civitas.experiments import atomic_json

LEVELS = 4
OUTPUTS = list(MOMENTS) + ["loss"]


def value(name, u):
    default, lo, hi, _ = FREE_PARAMETERS[name]
    v = lo + u * (hi - lo)
    return int(round(v)) if isinstance(default, int) else round(float(v), 4)


def trajectories(r, seed=7):
    rng = np.random.default_rng(seed)
    names = sorted(FREE_PARAMETERS)
    delta = LEVELS / (2 * (LEVELS - 1))
    grid = np.arange(LEVELS // 2) / (LEVELS - 1)
    out = []
    for _ in range(r):
        x = rng.choice(grid, len(names))
        points = [dict(zip(names, (value(n, u) for n, u in zip(names, x))))]
        for j in rng.permutation(len(names)):
            x = x.copy()
            x[j] = x[j] + delta if x[j] + delta <= 1 else x[j] - delta
            points.append(dict(zip(names, (value(n, u) for n, u in zip(names, x)))))
        out.append(points)
    return out


def output(row, name):
    if row["status"] != "ok":
        return None
    return row["loss"] if name == "loss" else row["moments"].get(name)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--trajectories", type=int, default=4)
    p.add_argument("--households", type=int, default=400)
    p.add_argument("--steps", type=int, default=28)
    p.add_argument("--warmup", type=int, default=8)
    p.add_argument("--workers", type=int, default=2)
    a = p.parse_args()
    paths = trajectories(a.trajectories)
    jobs = [(pt, 500 + t, a.households, a.steps, a.warmup) for t, path in enumerate(paths) for pt in path]
    with ProcessPoolExecutor(a.workers) as pool:
        rows = list(pool.map(evaluate, jobs))
    k = len(FREE_PARAMETERS)
    effects = {n: {o: [] for o in OUTPUTS} for n in FREE_PARAMETERS}
    for t in range(len(paths)):
        seg = rows[t * (k + 1):(t + 1) * (k + 1)]
        for prev, cur, pa, pb in zip(seg, seg[1:], paths[t], paths[t][1:]):
            moved = [n for n in FREE_PARAMETERS if pa[n] != pb[n]]
            if len(moved) != 1:
                continue
            n = moved[0]
            _, lo, hi, _ = FREE_PARAMETERS[n]
            step = (pb[n] - pa[n]) / (hi - lo)
            for o in OUTPUTS:
                x, y = output(prev, o), output(cur, o)
                if x is not None and y is not None and step:
                    effects[n][o].append((y - x) / step)
    summary = {n: {o: (dict(mu_star=fmean(abs(e) for e in v), sigma=pstdev(v), n=len(v)) if v else None)
                   for o, v in per.items()} for n, per in effects.items()}
    ranking = sorted(FREE_PARAMETERS, key=lambda n: -(summary[n]["loss"]["mu_star"] if summary[n]["loss"] else 0))
    atomic_json(a.output, dict(schema_version=1, method=__doc__.strip(), levels=LEVELS, trajectories=paths,
                               households=a.households, steps=a.steps, warmup=a.warmup, runs=rows,
                               summary=summary, loss_ranking=ranking,
                               errors=sum(r["status"] != "ok" for r in rows)))
    print(json.dumps({n: summary[n]["loss"] for n in ranking}, indent=1))
