"""Measure CIVITAS scenarios against observed euro-area aggregates.

Runs each scenario through the actual engine, checks every accounting
discrepancy is zero, and writes a JSON and Markdown reality-gap report.
The report never changes the run and never turns a gap into a pass.
"""
import argparse
import json
import sys
import time
from dataclasses import replace
from pathlib import Path

from civitas.engine import Simulation
from civitas.experiments import atomic_json
from civitas.model import Scenario
from civitas.persistence import config_digest
from civitas.reality_gap import markdown, report

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'qualification'))
CHECKS = ('money_discrepancy_cents', 'goods_discrepancy_units', 'loan_discrepancy_cents', 'resource_discrepancy_units')


def scenarios(seed, steps):
    import fiscal_transmission
    yield 'fiscal_control_two_bank', dict(fiscal_transmission.cases(seed))['control']
    yield 'integrated_funded_economy_v1', Scenario.from_file(ROOT / 'scenarios/integrated_funded_economy_v1.json')
    from civitas.euro_area_genesis import scenario as genesis
    evidence = ROOT / 'docs/implementation/realistic-macro-evidence/calibration_v2.json'
    params = json.loads(evidence.read_text())['best'] if evidence.exists() else None
    yield 'euro_area_genesis_calibrated', genesis(seed=seed, households=600, steps=steps, params=params)


def run(c, steps):
    c = replace(c, steps=steps)
    s = Simulation(c)
    periods, started = [], time.perf_counter()
    for _ in range(steps):
        m = s.step().metrics
        bad = {k: m[k] for k in CHECKS if m.get(k, 0) != 0}
        if bad:
            raise AssertionError(f'accounting discrepancy {bad}')
        periods.append(m)
    return c, periods, time.perf_counter() - started


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--steps', type=int, default=40)
    p.add_argument('--warmup', type=int, default=8)
    p.add_argument('--seed', type=int, default=7)
    p.add_argument('--periods-per-year', type=int, default=4)
    a = p.parse_args()
    a.output.mkdir(parents=True, exist_ok=True)
    summary = {}
    for name, c in scenarios(a.seed, a.steps):
        c = replace(c, seed=a.seed)
        c, periods, seconds = run(c, a.steps)
        rep = report(periods, periods_per_year=a.periods_per_year, warmup=a.warmup, scenario=c)
        rep.update(scenario=name, config_sha256=config_digest(c), seed=a.seed, steps=a.steps,
                   runtime_seconds_not_benchmark=round(seconds, 2))
        atomic_json(a.output / f'{name}.json', rep)
        (a.output / f'{name}.md').write_text(f'## {name}\n\n' + markdown(rep), encoding='utf-8')
        summary[name] = dict(counts=rep['counts'], facts={k: v['status'] for k, v in rep['stylized_facts'].items()})
    atomic_json(a.output / 'summary.json', summary)
    print(json.dumps(summary, indent=1))
