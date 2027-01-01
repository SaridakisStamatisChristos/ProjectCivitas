"""Two real crises the closed economy was never fitted to: 2008-2009 and 2011-2013.

Only causes from outside the model are imposed; what households, firms, banks and the central bank
do about them is the model's own answer. Expected ranges were committed before the first run.

Each seed is run twice with the same random shocks: once calm, once with the episode. Results are
compared with what happened relative to a trend of 1% a year, which is the calm run's trend. Ranges
go from half to one and a quarter times the actual change.

Actual output, consumption and investment: Eurostat series in euro_area_timeseries_v1.json.
In the first run (crises_first_run.json) the causes were trade, credit, energy and budgets only; the
confidence inputs were added after it. After the third run (crises_before_input_repair_run.json) the 2008
stimulus was split by type and the energy path replaced by reported prices. The expected ranges have not been changed.

The years 2000-2019 as a whole were used to set the size of the ordinary confidence shock, so the
volatility of this period was seen; the episodes themselves were not.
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
EPISODES = {
    "2008": dict(
        first_quarter="2008-Q3",
        # Export volumes relative to trend: -12.8% in 2009, with quarters of -8.0, -1.1, +2.9 and +1.9%
        # (Banco de Espana, Annual Report 2009); the last quarter of 2008 and the recovery are assumptions.
        demand=[9900, 9200, 8350, 8150, 8300, 8350, 8500, 8700, 8800, 8900, 9000, 9000],
        # Money-market stress raised company lending rates by up to one point (ECB WP 2311); shape assumed.
        spread=[5, 20, 25, 25, 20, 15, 10, 10, 5, 5, 5, 5],
        # World prices relative to the end of 2007, which is also the base of the actual outcomes below, and to 2%
        # trend inflation. Oil in euros a barrel: 65.9 on average in 2008, 44.6 in 2009 and 60.7 in 2010, with
        # 51.2, 56.0, 62.6, 59.6 and 64.4 from the end of 2009 (ECB Annual Report 2010); other quarters are
        # approximate. Imported food and raw materials are added with three quarters of the weight of energy
        # (assumption): prices +2% in 2008, -18.5% in 2009, then +27 to +52% (ECB Monthly Bulletin 6/2010).
        # Food grown at home is left out: it cannot be made dearer here without paying the money abroad.
        energy=[12800, 5850, 4150, 5700, 6500, 7500, 8900, 11100, 10500, 11700, 13500, 13800],
        # Economic Sentiment Indicator, distance from its long-run average of 100 (European Commission):
        # 89.9, 75.8, 65.7, 69.9 and about 80 to the third quarter of 2009, 91 at the end of the year. The index
        # is scaled so that ten points are one standard deviation. It measures mood, which partly follows the
        # recession itself, so this input is not purely a cause.
        mood=[-1.0, -2.4, -3.4, -3.0, -2.0, -1.1, -0.4, 0],
        # Euro-area stimulus by type, % of GDP in 2009 and 2010 (ECB WP 1483, table 5): households 0.4 and 0.3,
        # public investment 0.3 and 0.2, and about 0.1 a year for labour-market measures, paid to households here.
        # About 0.2 a year went to businesses; the model has no such payment, so it is missing.
        support=[0, 0] + [0.005] * 4 + [0.004] * 4 + [0, 0], purchases=[], works=[0, 0] + [0.003] * 4 + [0.002] * 4,
        expected={
            "real_gdp_worst_year": ([-0.080, -0.032], "2009 was 4.9% below end-2007, about 6.4% below trend"),
            "consumption_worst_year": ([-0.039, -0.015], "2009 was 1.5% below end-2007, about 3.1% below trend"),
            "investment_worst_year": ([-0.210, -0.085], "2010 was 14.3% below end-2007, about 17% below trend"),
            "unemployment_worst_year": ([0.013, 0.033], "from about 7.4% to 10% (Banco de Espana, Annual Report 2009)"),
            "inflation_worst_year": ([-0.0375, -0.010], "from 3.3% in 2008 to 0.3% in 2009 (ECB)"),
            "public_balance_worst_year": ([-0.054, -0.021], "from a deficit near 2% of GDP in 2008 to over 6% in 2009"),
        }),
    "2012": dict(
        first_quarter="2011-Q1", demand=[], energy=[], works=[],
        # The sovereign crisis raised company lending rates by up to one point (ECB WP 2311); shape assumed.
        spread=[0, 5, 10, 20, 25, 25, 20, 20, 15, 15, 10, 10],
        # Same index: about 107 at the start of 2011, 94.8 in October, 93.4 in January 2012, about 86 in the
        # third quarter, 89 to 90 in early 2013, 96.9 in September, 100 at the end of 2013; gaps interpolated.
        mood=[0.7, 0.5, -0.2, -0.6, -0.6, -0.9, -1.4, -1.4, -1.0, -1.0, -0.5, -0.1, 0],
        # Budgets were tightened by 1.5% of GDP in 2012 (European Commission). One point a year in 2011 and
        # 2013 is an assumption. Half comes from public purchases and payroll, half from lower transfers.
        support=[-x / 2 for x in (0.0025, 0.005, 0.0075, 0.01, 0.014, 0.018, 0.021, 0.025, 0.028, 0.030, 0.033, 0.035, 0.035, 0.035)],
        purchases=[x / 2 for x in (0.0025, 0.005, 0.0075, 0.01, 0.014, 0.018, 0.021, 0.025, 0.028, 0.030, 0.033, 0.035, 0.035, 0.035)],
        expected={
            "real_gdp_worst_year": ([-0.038, -0.015], "mid-2012 to mid-2013 was 1.3% below early 2011, about 3% below trend"),
            "consumption_worst_year": ([-0.046, -0.018], "2.0% below early 2011, about 3.7% below trend"),
            "investment_worst_year": ([-0.088, -0.035], "5.3% below early 2011, about 7% below trend"),
            "unemployment_worst_year": ([0.010, 0.026], "from 10% to 12%"),
            "public_balance_worst_year": ([0.005, 0.040], "the deficit fell, by less than the measures taken"),
        }),
}


def observe(c, quick):
    s, rows = Simulation(c, history_audit_every=25, audit_every=25 if quick else 1), []
    for _ in range(c.steps):
        m = s.step().metrics
        k = 2 * c.firms_per_sector
        rows.append(dict(y=real_gdp(m), c=real_consumption(m), i=real_investment(m), u=m["total_unemployed"] / m["labor_force"],
                         gdp=m["macro_nominal_final_use_ex_inventory_cents"] + m["fiscal_public_wages_cents"],
                         p=fmean(int(s.state.prices[f]) for f in range(k, k + c.firms_per_sector) if s.state.firm_active[f]),
                         b=m["fiscal_monetary_regime"]["indicators"]["overall_cash_balance"],
                         public=sum(r["budget_cents"] for r in c.public_budget["orders"] + c.public_budget["payroll"] if r["step"] == m["step"])
                         if "step" in m else None, x=m["export_units"], r=(m.get("monetary_policy_decision") or {}).get("rate_bps")))
    s.verify_history()
    return rows


def with_episode(c, e, calm):
    """The same economy with the episode's causes switched on."""
    def rows(values):
        return [dict(step=START + i, bps=v) for i, v in enumerate(values)]
    p, budget = c.macro_closure_policy, c.public_budget
    foreign, spread = dict(p["foreign"]), dict(p["credit_spread"])
    for key, name in (("demand", "demand_path"), ("energy", "energy_path")):
        if e[key]:
            foreign[name] = [dict(step=0, bps=10000)] + rows(e[key])
    spread["path"] = [dict(step=0, bps=0)] + rows(e["spread"])
    mood = dict(p["confidence"], path=[dict(step=START + i, sd_bps=round(10000 * v)) for i, v in enumerate(e["mood"])])
    support = [dict(step=START + i, cents=round(x * calm[START + i]["gdp"])) for i, x in enumerate(e["support"]) if x]
    for i, x in enumerate(e["purchases"]):
        t = START + i
        planned = sum(r["budget_cents"] for r in budget["orders"] + budget["payroll"] if r["step"] == t)
        keep = max(0.0, 1 - x * calm[t]["gdp"] / planned) if planned else 1.0
        budget = dict(budget, orders=[dict(r, units=round(r["units"] * keep), budget_cents=round(r["budget_cents"] * keep))
                                      if r["step"] == t else r for r in budget["orders"]],
                      payroll=[dict(r, max_workers=round(r["max_workers"] * keep), budget_cents=round(r["budget_cents"] * keep))
                               if r["step"] == t else r for r in budget["payroll"]])
    for i, x in enumerate(e["works"]):
        t = START + i
        planned = sum(r["budget_cents"] for r in budget["orders"] if r["step"] == t and r["purpose"] == "investment")
        more = 1 + x * calm[t]["gdp"] / planned if planned else 1.0
        budget = dict(budget, orders=[dict(r, units=round(r["units"] * more), budget_cents=round(r["budget_cents"] * more))
                                      if r["step"] == t and r["purpose"] == "investment" else r for r in budget["orders"]])
    return replace(c, public_budget=budget, macro_closure_policy=dict(p, foreign=foreign, credit_spread=spread, support=support, confidence=mood))


def calm_version(c, e):
    p = c.macro_closure_policy
    foreign, spread = dict(p["foreign"]), dict(p["credit_spread"], path=[dict(step=0, bps=0)])
    for key, name in (("demand", "demand_path"), ("energy", "energy_path")):
        if e[key]:
            foreign[name] = [dict(step=0, bps=10000)]
    return replace(c, macro_closure_policy=dict(p, foreign=foreign, credit_spread=spread))


def pair(job):
    name, seed, households, firms, quick = job
    e = EPISODES[name]
    c = scenario(seed=seed, households=households, firms_per_sector=firms, steps=START + 14, closure=True)
    calm = observe(calm_version(c, e), quick)
    crisis = observe(with_episode(c, e, calm), quick)
    keys = [k for k in calm[0] if k != "public"]
    if [[r[k] for k in keys] for r in calm[:START - 1]] != [[r[k] for k in keys] for r in crisis[:START - 1]]:
        raise AssertionError("the pair differs before the episode")
    years = [range(START + i, START + i + 4) for i in range(11)]

    def change(key, w):
        return sum(crisis[t][key] for t in w) / sum(calm[t][key] for t in w) - 1

    def balance(rows, w):
        return sum(rows[t]["b"] for t in w) / sum(rows[t]["gdp"] for t in w)
    price = [b["p"] / a["p"] for a, b in zip(calm, crisis)]
    shift = [balance(crisis, w) - balance(calm, w) for w in years]
    found = dict(real_gdp_worst_year=min(change("y", w) for w in years), consumption_worst_year=min(change("c", w) for w in years),
                 investment_worst_year=min(change("i", w) for w in years),
                 unemployment_worst_year=max(fmean(crisis[t]["u"] - calm[t]["u"] for t in w) for w in years),
                 inflation_worst_year=min(price[t] / price[t - 4] - 1 for t in range(START + 3, START + 14)),
                 public_balance_worst_year=max(shift) if name == "2012" else min(shift))
    path = [{k: round(b[k] / a[k] - 1, 5) for k in ("y", "c", "i", "p", "x")} | dict(u=round(b["u"] - a["u"], 5), rate_bps=(b["r"] or 0) - (a["r"] or 0))
            for a, b in zip(calm[START:], crisis[START:])]
    return dict(seed=seed, found=found, path=path)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--episodes", nargs="+", default=list(EPISODES), choices=list(EPISODES))
    p.add_argument("--seeds", type=int, nargs="+", default=[1401, 1402, 1403, 1404])
    p.add_argument("--households", type=int, default=400)
    p.add_argument("--firms", type=int, default=20)
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--quick", action="store_true", help="audit every 25 quarters only: same results, for trying ideas")
    a = p.parse_args()
    out = {}
    with ProcessPoolExecutor(a.workers) as pool:
        runs = list(pool.map(pair, [(e, s, a.households, a.firms, a.quick) for e in a.episodes for s in a.seeds]))
    for n, e in enumerate(a.episodes):
        mine = runs[n * len(a.seeds):(n + 1) * len(a.seeds)]
        out[e] = dict(results={k: dict(model=(v := fmean(r["found"][k] for r in mine)), expected=band, actual=why,
                                       status="inside" if band[0] <= v <= band[1] else "outside", by_seed=[r["found"][k] for r in mine])
                               for k, (band, why) in EPISODES[e]["expected"].items()},
                      mean_path=[{k: fmean(r["path"][t][k] for r in mine) for k in mine[0]["path"][0]} for t in range(len(mine[0]["path"]))])
        print(e, json.dumps({k: (round(v["model"], 4), v["expected"], v["status"]) for k, v in out[e]["results"].items()}))
        for k in ("y", "c", "i", "p", "x", "u"):
            print("  ", k, [round(100 * r[k], 1) for r in out[e]["mean_path"]])
        print("   rate", [round(r["rate_bps"]) for r in out[e]["mean_path"]])
    inputs = {e: {k: v for k, v in EPISODES[e].items() if k != "expected"} for e in a.episodes}
    atomic_json(a.output, dict(schema_version=1, seeds=a.seeds, households=a.households, firms_per_sector=a.firms, start_quarter=START,
                               audited_every_quarter=not a.quick, inputs=inputs, episodes=out))
