"""Interest rates, tested last: does a one-point rise move the closed economy about as much as
estimates for the euro area say? Ranges were declared and committed before the first run.

Pairs share seed, state and every random shock. Both arms fix the policy rate path, so that the
rule does not undo the change: the control stays at the opening rate; the other is one point a year
(25 bps a quarter) higher for four quarters, then returns in equal steps over four more.
"""
import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path
from statistics import fmean

from civitas.engine import Simulation
from civitas.euro_area_genesis import scenario
from civitas.experiments import atomic_json
from civitas.reality_gap import real_consumption, real_gdp, real_investment

START = 20
RISE = [25, 25, 25, 25, 20, 15, 10, 5]
EXPECTED = {
    "real_gdp_trough": ([-0.0161, -0.0037], "-0.99% after about a year, 90% band -1.61 to -0.37 (Federal Reserve FEDS "
                        "Notes, 12 Nov 2024); -1 point on average in ECB models (Lane, 16 Feb 2023)"),
    "trough_quarter": ([2, 8], "troughs of the same estimates: between half a year and two years"),
    "annual_inflation_change": ([-0.006, -0.001], "-0.3 points at the peak on average in ECB models, halved and doubled"),
    "investment_over_consumption_response": ([1.5, 20], "investment falls by more than consumption"),
    "unemployment_change_peak": ([0.001, 0.01], "direction certain, size a judgement (Okun coefficient near one half)"),
}


def observe(c, quick=False):
    s, rows = Simulation(c, history_audit_every=25, audit_every=25 if quick else 1), []
    for _ in range(c.steps):
        m = s.step().metrics
        k = 2 * c.firms_per_sector
        sold = sorted(int(s.state.prices[f]) for f in range(k, k + c.firms_per_sector) if s.state.firm_active[f])
        rows.append(dict(y=real_gdp(m), c=real_consumption(m), i=real_investment(m), p=fmean(sold),
                         u=m["total_unemployed"] / m["labor_force"]))
    s.verify_history()
    return rows


def pair(job):
    seed, households, firms, points, quick = job
    c = scenario(seed=seed, households=households, firms_per_sector=firms, steps=START + 14, closure=True)
    neutral, out = c.central_bank_rate_bps, []
    for extra in ([], [round(points * x) for x in RISE]):
        rows = [dict(step=START + i, rate_bps=max(0, neutral + x)) for i, x in enumerate(extra)]
        if rows:
            rows.append(dict(step=START + len(RISE), rate_bps=neutral))
        out.append(observe(replace(c, central_bank_rule=dict(mode="scheduled", floor_bps=0, cap_bps=400, schedule=rows)), quick))
    if out[0][:START] != out[1][:START]:
        raise AssertionError("the pair differs before the change")
    return [[dict(y=b["y"] / a["y"] - 1, c=b["c"] / a["c"] - 1, i=b["i"] / a["i"] - 1, p=b["p"] / a["p"] - 1, u=b["u"] - a["u"])
             for a, b in zip(*out)][START:]]


def effects(paths):
    """Mean response across seeds first, then its shape: single seeds are noisy."""
    mean = {k: [fmean(p[t][k] for p in paths) for t in range(len(paths[0]))] for k in "ycipu"}
    smooth = {k: [fmean(v[max(0, t - 1):t + 2]) for t in range(len(v))] for k, v in mean.items()}
    low = min(range(12), key=lambda t: smooth["y"][t])
    inflation = [mean["p"][t] - (mean["p"][t - 4] if t >= 4 else 0) for t in range(12)]
    return {"real_gdp_trough": smooth["y"][low], "trough_quarter": low + 1, "annual_inflation_change": min(inflation),
            "investment_over_consumption_response": fmean(mean["i"][:8]) / fmean(mean["c"][:8]) if fmean(mean["c"][:8]) else None,
            "unemployment_change_peak": max(smooth["u"][:12])}, mean


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--seeds", type=int, nargs="+", default=[1201, 1202, 1203, 1204, 1205, 1206])
    p.add_argument("--households", type=int, default=400)
    p.add_argument("--firms", type=int, default=20)
    p.add_argument("--points", type=float, default=1, help="size of the rise in points a year (may be negative)")
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--quick", action="store_true", help="audit every 25 quarters only: same results, for trying ideas")
    a = p.parse_args()
    with ProcessPoolExecutor(a.workers) as pool:
        paths = [x[0] for x in pool.map(pair, [(s, a.households, a.firms, a.points, a.quick) for s in a.seeds])]
    found, mean = effects(paths)
    result = {k: dict(model=found[k], expected=r, basis=why, status=None if found[k] is None else
                      "inside" if r[0] <= found[k] <= r[1] else "outside") for k, (r, why) in EXPECTED.items()}
    atomic_json(a.output, dict(schema_version=1, points=a.points, rise_bps_per_quarter=RISE, seeds=a.seeds, households=a.households, audited_every_quarter=not a.quick,
                               firms_per_sector=a.firms, results=result, mean_response=mean,
                               by_seed=[dict(seed=s, mean_gdp_first_8=fmean(x["y"] for x in q[:8])) for s, q in zip(a.seeds, paths)]))
    print(json.dumps({k: (v["model"], v["expected"], v["status"]) for k, v in result.items()}))
    print({k: [round(100 * x, 2) for x in v] for k, v in mean.items()})
