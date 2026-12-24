"""R0.5: long euro-area run at scale, resumable from checkpoints.

Writes one JSON line of summary metrics per quarter and an engine checkpoint
every --every quarters; on restart it resumes from the last checkpoint and
truncates the metrics log to match, so results are identical to an
uninterrupted run (exact restart is a tested engine property).
"""
import argparse
import json
import time
from pathlib import Path

from civitas.engine import Simulation
from civitas.euro_area_genesis import scenario
from civitas.persistence import checkpoint_load, checkpoint_save
from civitas.reality_gap import markdown, report

CHECKS = ('money_discrepancy_cents', 'goods_discrepancy_units', 'loan_discrepancy_cents', 'resource_discrepancy_units')
KEEP = ('step', 'employed', 'total_employed', 'total_unemployed', 'labor_force', 'production_units', 'consumption_units',
        'macro_reference_net_output_cents', 'macro_reference_consumption_cents', 'macro_reference_capital_formation_cents',
        'macro_reference_government_consumption_cents', 'macro_reference_inventory_change_cents',
        'macro_nominal_consumption_cents', 'macro_nominal_government_consumption_cents', 'fiscal_public_wages_cents',
        'macro_external_capital_purchase_cents', 'macro_own_capital_conversion_quote_cents',
        'macro_nominal_government_investment_cents', 'macro_nominal_final_use_ex_inventory_cents',
        'macro_nominal_gross_output_quote_cents', 'macro_intermediate_purchase_cents', 'wages_cents',
        'government_resource_fee_cents', 'public_cash_statement', 'fiscal_monetary_regime', 'firm_loan_liabilities_cents',
        'broad_money_cents', 'bank_reserves_cents', 'bank_book_equity_cents', 'macro_disposable_income_less_consumption_cents',
        'disposable_income_total_cents', 'modeled_net_worth_gini', 'price_indices', 'employed')


def slim(m):
    out = {k: m[k] for k in KEEP if k in m}
    out['fiscal_monetary_regime'] = {'indicators': m['fiscal_monetary_regime']['indicators']}
    return out


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--calibration', type=Path)
    p.add_argument('--households', type=int, default=10000)
    p.add_argument('--firms-per-sector', type=int, default=34)
    p.add_argument('--steps', type=int, default=40)
    p.add_argument('--every', type=int, default=4)
    p.add_argument('--seed', type=int, default=11)
    a = p.parse_args()
    a.output.mkdir(parents=True, exist_ok=True)
    params = json.loads(a.calibration.read_text())['best'] if a.calibration else None
    log, ckpt = a.output / 'periods.jsonl', a.output / 'checkpoint.npz'
    if ckpt.exists():
        cfg, state, rng = checkpoint_load(ckpt)
        sim = Simulation(cfg, state=state, rng_state=rng)
        lines = log.read_text().splitlines()[:state.step]
        log.write_text(''.join(line + '\n' for line in lines))
    else:
        cfg = scenario(seed=a.seed, households=a.households, firms_per_sector=a.firms_per_sector, steps=a.steps, params=params)
        sim = Simulation(cfg)
        log.write_text('')
    timings, checkpoint_failures = [], []
    while sim.state.step < cfg.steps:
        started = time.perf_counter()
        m = sim.step().metrics
        if any(m.get(k, 0) for k in CHECKS):
            raise AssertionError('accounting discrepancy')
        timings.append(round(time.perf_counter() - started, 1))
        with log.open('a') as handle:
            handle.write(json.dumps(slim(m), sort_keys=True) + '\n')
        if sim.state.step % a.every == 0 or sim.state.step == cfg.steps:
            try:
                checkpoint_save(ckpt, cfg, sim.state, sim.rng.bit_generator.state)
            except ValueError as exc:  # e.g. the engine's 512 MiB checkpoint safety bound
                checkpoint_failures.append(dict(step=sim.state.step, error=str(exc)))
        print(sim.state.step, timings[-1], flush=True)
    periods = [json.loads(line) for line in log.read_text().splitlines()]
    rep = report(periods, warmup=min(8, len(periods) - 1), scenario=cfg)
    rep.update(households=a.households, firms=3 * a.firms_per_sector, steps=cfg.steps, seed=a.seed,
               recent_step_seconds_not_benchmark=timings, checkpoint_failures=checkpoint_failures)
    (a.output / 'report.json').write_text(json.dumps(rep, indent=1, sort_keys=True))
    (a.output / 'report.md').write_text(markdown(rep))
