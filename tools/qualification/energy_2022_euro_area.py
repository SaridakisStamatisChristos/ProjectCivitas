"""The 2022 energy shock, replayed: the first test of the closed economy against an episode
it was not built on. Expected ranges are declared here and were committed before the first run.

Each pair shares seed, state and every random shock. Only the price of imported energy differs:
the control keeps it on trend, the other follows a path whose 2022 average makes net energy
imports rise from 1.9% of GDP (2021) to 4.0% (2022), as in the ECB Economic Bulletin 6/2023.
The quarterly shape (a rise from mid-2021, a peak in 2022-Q3, a fall in 2023) is an assumption.

A third run adds the aid that governments paid. Since January 2027 that run is the one judged, against the
same ranges as before; the run without aid is still reported.

The comparison is with published estimates of what the energy shock did, not with the raw 2022
outcomes, which also contain the reopening after the pandemic and supply bottlenecks.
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
from civitas.reality_gap import real_gdp

START = 20  # stands for 2021-Q3
PATH = [13000, 16000, 19000, 21000, 24000, 20000, 15000, 12000, 11000, 10000]  # mean of 2022 (items 3-6) 21000
# Aid that governments paid, as a share of GDP: 1.9% in 2022, 1.8% in 2023 and 0.5% in 2024 (ECB Economic
# Bulletin 2/2023, box 9). Little was paid before 2022, and more towards the end of that year; the steps within
# 2022 are an assumption. All of it is paid to households here, although about half really lowered prices.
SUPPORT = [0, 0, 0.010, 0.016, 0.022, 0.028] + [0.018] * 4 + [0.005] * 4
EXPECTED = {
    "energy_bill_change_2022_share_of_gdp": ([0.015, 0.027], "input check: 1.9% to 4.0% of GDP (ECB EB 6/2023)"),
    "trade_balance_change_2022_share_of_gdp": ([-0.030, -0.010],
        "energy terms-of-trade loss of 2.4 points of GDP from 2021-Q3 to 2022-Q3 (ECB EB 2/2023)"),
    "real_gdp_change_worst_year": ([-0.020, -0.003], "ECB models: 0.6 (direct) to 0.9 points in total (EB 2/2023), halved and doubled"),
    "consumer_price_level_change_peak": ([0.02, 0.065],
        "headline inflation rose from 4.1% to 10.6% in the year to October 2022; energy explains part of those 6.5 points"),
    "real_wage_change_2022": ([-0.06, -0.01], "pay per worker lagged prices in 2022"),
    "unemployment_change_worst_year": ([0.0, 0.015], "no visible rise in the data (6.8% in 2022); models show a small one"),
}


def observe(c, quick=False):
    s, rows = Simulation(c, history_audit_every=25, audit_every=25 if quick else 1), []
    for _ in range(c.steps):
        m = s.step().metrics
        gdp = m["macro_nominal_final_use_ex_inventory_cents"] + m["fiscal_public_wages_cents"]
        n, k = len(s.state.prices) // 3, 2 * (len(s.state.prices) // 3)
        sold = [(int(s.state.prices[f])) for f in range(k, k + n) if s.state.firm_active[f]]
        rows.append(dict(gdp=gdp, energy=m["energy_import_cents"], exports=m["export_sales_cents"],
                         imports=m["import_payments_cents"], price=sorted(sold)[len(sold) // 2],
                         real=real_gdp(m), wage=fmean(m["wage_market"]["offers"]), u=m["total_unemployed"] / m["labor_force"]))
    s.verify_history()
    return rows


def compare(base, shock):
    y = range(START + 2, START + 6)                      # 2022
    years = [range(START + i, START + i + 4) for i in range(0, 9)]

    def total(rows, key, when):
        return sum(rows[t][key] for t in when)

    def share(rows, key, when):
        return total(rows, key, when) / total(rows, "gdp", when)
    trade = [share(r, "exports", y) - share(r, "imports", y) for r in (shock, base)]
    price = [shock[t]["price"] / base[t]["price"] - 1 for t in range(len(base))]
    wage = [shock[t]["wage"] / base[t]["wage"] / (1 + price[t]) - 1 for t in range(len(base))]
    return {
        "energy_bill_change_2022_share_of_gdp": share(shock, "energy", y) - share(base, "energy", y),
        "trade_balance_change_2022_share_of_gdp": trade[0] - trade[1],
        "real_gdp_change_worst_year": min(total(shock, "real", w) / total(base, "real", w) - 1 for w in years),
        "consumer_price_level_change_peak": max(price[START:START + 12]),
        "real_wage_change_2022": fmean(wage[t] for t in y),
        "unemployment_change_worst_year": max(fmean(shock[t]["u"] - base[t]["u"] for t in w) for w in years),
    }


def pair(job):
    seed, households, firms, quick = job
    c = scenario(seed=seed, households=households, firms_per_sector=firms, steps=START + 14, closure=True)

    def path(rows):
        q = c.macro_closure_policy
        return replace(c, macro_closure_policy=dict(q, foreign=dict(q["foreign"], energy_path=rows)))
    base = observe(path([dict(step=0, bps=10000)]), quick)
    dear = path([dict(step=0, bps=10000)] + [dict(step=START + i, bps=b) for i, b in enumerate(PATH)])
    shock = observe(dear, quick)
    rows = [dict(step=START + i, cents=round(x * base[START + i]["gdp"])) for i, x in enumerate(SUPPORT) if x]
    aided = observe(replace(dear, macro_closure_policy=dict(dear.macro_closure_policy, support=rows)), quick)
    if base[:START - 1] != shock[:START - 1]:  # quotes for the shock quarter are posted one quarter earlier
        raise AssertionError("the pair differs before the shock")
    return dict(seed=seed, effects=compare(base, aided), without_support=compare(base, shock))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--seeds", type=int, nargs="+", default=[1101, 1102, 1103, 1104])
    p.add_argument("--households", type=int, default=400)
    p.add_argument("--firms", type=int, default=20)
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--quick", action="store_true", help="audit every 25 quarters only: same results, for trying ideas")
    a = p.parse_args()
    with ProcessPoolExecutor(a.workers) as pool:
        runs = list(pool.map(pair, [(seed, a.households, a.firms, a.quick) for seed in a.seeds]))
    def verdict(arm):
        mean = {k: fmean(r[arm][k] for r in runs) for k in EXPECTED}
        return {k: dict(model=mean[k], expected=lo_hi, basis=why, status="inside" if lo_hi[0] <= mean[k] <= lo_hi[1] else "outside",
                        by_seed=[r[arm][k] for r in runs]) for k, (lo_hi, why) in EXPECTED.items()}
    results, without = verdict("effects"), verdict("without_support")
    atomic_json(a.output, dict(schema_version=1, start_quarter=START, energy_path_bps=PATH, seeds=a.seeds,
                               households=a.households, audited_every_quarter=not a.quick, firms_per_sector=a.firms, support_share_of_gdp=SUPPORT, results=results, without_support=without))
    for name, v in (("with support", results), ("without", without)):
        print(name, json.dumps({k: (round(x["model"], 4), x["expected"], x["status"]) for k, x in v.items()}))
