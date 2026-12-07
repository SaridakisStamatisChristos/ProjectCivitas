"""E8b: funded physical capital investment with matched capital controls."""
from __future__ import annotations
import argparse
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory

import numpy as np
from civitas.engine import Simulation
from civitas.experiments import atomic_json, canonical, digest, read_json, runtime
from civitas.model import Scenario
from civitas.persistence import checkpoint_load, checkpoint_save
from research.run_treasury_factorial import paired_initial, POLICY
from research.run_incremental_consumption import FIELDS, KEYS
from research.qualify_incremental_1000 import POLICY_CASH

from research.run_resource_sensitivity import build as build_resource, screen, verify_resource
from research.resource_viability import resource_gate

ARMS = {f"{price}_{mode}": (price,mode) for price in ("fixed","adaptive")
        for mode in ("zero","locked","investment")}
SEEDS = (42, 101, 102)
PERIODS = 1000
CHECKPOINTS = (1, 12, 30, 60, 120, 180, 240, 300, 400, 500, 600, 700, 800, 900, 1000)


def build(seed, arm, *, allow_new_seed=False):
    if type(arm) is not str or arm not in ARMS:
        raise ValueError("unknown E8b arm")
    ref, fingerprint = build_resource(seed, 6, allow_new_seed=allow_new_seed)
    price,mode = ARMS[arm]
    c = replace(ref.scenario, price_adjustment=0.0 if price=="fixed" else .02,
        treasury_distribution=dict(POLICY,version=3),
        capital_enabled=True,cost_basis_accounting_enabled=True,
        initial_capital_units_per_firm=2500,capital_output_per_unit=2,
        capital_depreciation_rate=.04,capital_investment_budget_share=.4,
        capital_target_buffer=.2,capital_input_sector="goods")
    if mode!="zero":
        c=replace(c,household_savings_rate=.1,savings_emergency_food_enabled=False)
    if mode=="investment":
        c=replace(c,credit_enabled=True,credit_max_principal_per_firm_cents=6000000,
            credit_lender_savings_share=.25,credit_term_periods=12,
            credit_repayment_fraction=.25,credit_firm_cash_reserve_cents=100000)
    s=deepcopy(ref.state)
    s.firm_capital.fill(c.initial_capital_units_per_firm)
    s.initial_capital_total=len(s.firm_capital)*c.initial_capital_units_per_firm
    quote=next(q.price_cents for q in c.sectors if q.name==c.capital_input_sector)
    s.firm_capital_basis_cents.fill(c.initial_capital_units_per_firm*quote)
    fingerprint=digest(dict(base=fingerprint,capital=s.firm_capital.tolist(),
        basis=s.firm_capital_basis_cents.tolist()))
    return Simulation(c,state=s,
        rng_state=deepcopy(ref.rng.bit_generator.state)), fingerprint


def basket_index(prices, initial, weights):
    """Fixed sector-probability quote basket; not an observed CPI."""
    from math import isfinite
    if not (len(prices) == len(initial) == len(weights) and len(weights) > 0):
        raise ValueError("basket dimension mismatch")
    if any(not isfinite(float(v)) or v <= 0 for v in (*prices,*initial)):
        raise ValueError("invalid basket price")
    if any(not isfinite(float(w)) or w < 0 for w in weights) or not any(weights):
        raise ValueError("invalid basket weights")
    return sum(p*w for p,w in zip(prices,weights,strict=True))/sum(
        p*w for p,w in zip(initial,weights,strict=True))


def verify_price_transition(arm, opening, closing, cash):
    """Independent necessary conditions on realized quotes."""
    if arm not in ARMS:
        raise ValueError("unknown E8b arm")
    arm=ARMS[arm][0]
    assert len(opening)==len(closing)
    for old,new in zip(opening,closing,strict=True):
        old,new=int(old),int(new)
        assert old>0 and new>0
        if arm=="fixed":
            assert new==old
        else:
            # Floating evaluation of 1 +/- .02 can differ by one cent.
            assert max(1,old*98//100-1)<=new<=(old*102+99)//100+1
        if arm=="guarded" and new>old:
            assert 4*sum(int(h)>=new for h in cash)>=len(cash)


def run(seed, arm):
    sim, fingerprint = build(seed, arm)
    c, s = sim.scenario, sim.state
    rows = []
    money = s.initial_total_money
    opening = s.resource
    opening_savings = opening_principal = 0
    opening_capital = s.initial_capital_total
    price,mode = ARMS[arm]
    initial = [q.price_cents for q in c.sectors]
    weights = [q.demand_probability for q in c.sectors]
    quote_increases = quote_decreases = 0
    restart_verified = False
    probe = None
    for t in range(1, PERIODS+1):
        old_prices = sim.state.prices.copy()
        m = sim.step().metrics
        verify_price_transition(arm, old_prices, sim.state.prices, sim.state.household_cash)
        quote_increases += int(np.count_nonzero(sim.state.prices > old_prices))
        quote_decreases += int(np.count_nonzero(sim.state.prices < old_prices))
        sector_prices = [float(np.mean(sim.state.prices[k*c.firms_per_sector:(k+1)*c.firms_per_sector]))
                         for k in range(len(c.sectors))]
        basket = basket_index(sector_prices,initial,weights)
        assert m["step"] == t and m["total_money_cents"] == money
        assert all(v == 0 for k,v in m.items() if "discrepancy" in k and v is not None)
        verify_resource(opening, m, c.resource_capacity)
        opening = m["resource_stock"]
        assert opening == sim.state.resource
        saved = m["household_savings_stock_cents"]
        deposit = m["household_savings_deposited_cents"]
        income = m["disposable_income_total_cents"]
        assert m["household_savings_withdrawn_cents"] == 0
        advanced=m["loan_origination_cents"]
        repaid=m["loan_repayment_cents"]
        defaulted=m["loan_defaults_cents"]
        principal=m["firm_loan_liabilities_cents"]
        assert saved == opening_savings + deposit - advanced + repaid and 0 <= saved <= money
        assert principal == opening_principal + advanced - repaid - defaulted
        assert principal == m["household_loan_assets_cents"]
        assert m["capital_stock_units"] == opening_capital + m["capital_added_units"] - m["capital_depreciated_units"]
        assert m["firm_book_equity_discrepancy_cents"] == 0
        assert advanced <= m["capital_interfirm_purchases_cents"]
        opening_capital=m["capital_stock_units"]
        assert 0<=deposit*10<=income if mode!="zero" else deposit==saved==0
        if mode!="investment":
            assert advanced==repaid==defaulted==principal==0
        else:
            assert all(int(x)<=c.credit_max_principal_per_firm_cents for x in sim.state.firm_loan_liabilities_cents)
        opening_savings,opening_principal=saved,principal
        firm_cash = sum(map(int,sim.state.firm_cash))
        spendable_cash = sum(map(int,sim.state.household_cash))
        assert spendable_cash + saved + firm_cash + m["government_balance_cents"] == money
        rows.append(dict(m, firm_cash_cents=firm_cash,spendable_household_cash_cents=spendable_cash,
            circulating_cash_cents=money-saved,
            sector_quote_means_cents=sector_prices, fixed_basket_quote_index=basket,
            real_wage_bill_base_cents=m["wages_cents"]/basket,
            real_disposable_income_base_cents=income/basket,
            # Independent quote-index proxy for the original one-of-each basket.
            quote_index=float(np.mean(sim.state.prices))/float(np.mean(
                [q.price_cents for q in c.sectors]))))
        if t == 500:
            with TemporaryDirectory() as d:
                path = Path(d)/"checkpoint.npz"
                checkpoint_save(path,c,sim.state,sim.rng.bit_generator.state)
                config,loaded,rng = checkpoint_load(path)
                assert config.to_dict() == c.to_dict()
                probe = Simulation(config,state=loaded,rng_state=rng)
        elif 500 < t <= 520:
            assert probe.step().metrics == m
            assert probe.rng.bit_generator.state == sim.rng.bit_generator.state
            if t == 520:
                with TemporaryDirectory() as d:
                    pa,pb = Path(d)/"a.npz",Path(d)/"b.npz"
                    checkpoint_save(pa,c,sim.state,sim.rng.bit_generator.state)
                    checkpoint_save(pb,c,probe.state,probe.rng.bit_generator.state)
                    with np.load(pa,allow_pickle=False) as aa,np.load(pb,allow_pickle=False) as bb:
                        assert set(aa.files)==set(bb.files)
                        assert all(np.array_equal(aa[k],bb[k]) for k in aa.files)
                restart_verified = True
                probe = None
    summary, windows = screen(rows)
    checkpoints = {str(t): {k: rows[t-1].get(k,0) for k in FIELDS} for t in CHECKPOINTS}
    prior_match = None
    end_rng = digest(sim.rng.bit_generator.state)
    # Capital-enabled controls intentionally differ from historical E8a.
    # No exact economic replication is expected across that model boundary.
    last = rows[-100:]
    extraction = sum(m["resource_extracted"] for m in rows)
    regeneration = sum(m["resource_regenerated"] for m in rows)
    assert c.initial_resource + regeneration - extraction == rows[-1]["resource_stock"]
    last_extraction = sum(m["resource_extracted"] for m in last)
    last_regeneration = sum(m["resource_regenerated"] for m in last)
    assert rows[-101]["resource_stock"] + last_regeneration - last_extraction == rows[-1]["resource_stock"]
    ecological = resource_gate(final_stock=rows[-1]["resource_stock"],
        capacity=c.resource_capacity,extraction_total=last_extraction)
    economic = summary["survival_screen"] and summary["rolling_employment_gate"] and restart_verified
    advances=sum(m["loan_origination_cents"] for m in rows)
    repayments=sum(m["loan_repayment_cents"] for m in rows)
    defaults=sum(m["loan_defaults_cents"] for m in rows)
    assert advances-repayments-defaults==opening_principal
    capital_added=sum(m["capital_added_units"] for m in rows)
    capital_lost=sum(m["capital_depreciated_units"] for m in rows)
    assert s.initial_capital_total+capital_added-capital_lost==opening_capital
    total_investment=sum(m["capital_interfirm_purchases_cents"] for m in rows)
    credit_gate=(defaults==0 and advances>0) if mode=="investment" else None
    summary.update(seed=seed,arm=arm,multiplier=6,periods=PERIODS,
        economic_pass=economic,resource_gate=ecological,qualification_pass=economic and ecological,
        credit_gate=credit_gate,financial_qualification_pass=economic and ecological and credit_gate if mode=="investment" else None,
        initial_capital_units=s.initial_capital_total,
        final_capital_units=opening_capital,total_capital_added=capital_added,
        total_capital_depreciated=capital_lost,total_interfirm_investment_cents=total_investment,
        last100_capital_added=mean(m["capital_added_units"] for m in last),
        last100_capital_depreciated=mean(m["capital_depreciated_units"] for m in last),
        capital_checkpoints={str(t):{k:rows[t-1][k] for k in (
            "capital_stock_units","capital_added_units","capital_depreciated_units",
            "capital_interfirm_purchases_cents","firm_cost_basis_earnings_cents",
            "firm_book_equity_discrepancy_cents")} for t in CHECKPOINTS},
        total_loan_originations=advances,total_loan_repayments=repayments,total_loan_defaults=defaults,
        final_outstanding_principal=opening_principal,
        default_fraction=defaults/advances if advances else None,
        restart_verified=restart_verified,reference_6x_match=prior_match,
        zero_accounting_residuals=True,nonresource_opening_sha256=fingerprint,
        end_rng_sha256=end_rng,total_money_cents=money,
        resource_capacity=c.resource_capacity,initial_resource=c.initial_resource,
        maximum_theoretical_regeneration=c.resource_capacity//160,
        min_resource_stock=min(m["resource_stock"] for m in rows),
        first_zero_resource_period=next((m["step"] for m in rows if m["resource_stock"]==0),None),
        total_extraction=extraction,total_regeneration=regeneration,
        last100_extraction=last_extraction/100,last100_regeneration=last_regeneration/100,
        last100_net_stock_change=last_regeneration-last_extraction,
        last100_employment=mean(m["employment_rate"] for m in last),
        last100_price_mean_cents=mean(m["quoted_price_mean_cents"] for m in last),
        last100_firm_cash_share=mean(m["firm_cash_cents"]/money for m in last),
        end_resource_fraction=rows[-1]["resource_stock"]/c.resource_capacity,
        end_quote_index=rows[-1]["quote_index"],
        end_inverse_quote_index=1/rows[-1]["quote_index"],
        checkpoints=checkpoints,
        cash_checkpoints={str(t):{k:rows[t-1][k] for k in (
            "spendable_household_cash_cents","household_savings_stock_cents",
            "household_savings_deposited_cents","circulating_cash_cents",
            "disposable_income_total_cents","sales_cents","wages_cents","dividends_cents",
            "firm_cash_cents","loan_origination_cents","loan_repayment_cents",
            "loan_defaults_cents","firm_loan_liabilities_cents")} for t in CHECKPOINTS},
        quote_increases=quote_increases,quote_decreases=quote_decreases,
        price_checkpoints={str(t):{k:rows[t-1][k] for k in (
            "sector_quote_means_cents","fixed_basket_quote_index",
            "transaction_weighted_price_cents","real_wage_bill_base_cents",
            "real_disposable_income_base_cents")} for t in CHECKPOINTS},
        end_fixed_basket_index=rows[-1]["fixed_basket_quote_index"],
        last100_real_wage_bill=mean(m["real_wage_bill_base_cents"] for m in last),
        last100_real_disposable_income=mean(m["real_disposable_income_base_cents"] for m in last),
        last100_fixed_basket_index=mean(m["fixed_basket_quote_index"] for m in last),
        last100_budget_unmet=mean(m["unmet_budget_demand_units"] for m in last),
        last100_stock_unmet=mean(m["unmet_stock_demand_units"] for m in last),
        end_savings_cents=rows[-1]["household_savings_stock_cents"],
        end_circulating_cash_cents=rows[-1]["circulating_cash_cents"],
        realized_deposit_rate=(sum(m["household_savings_deposited_cents"] for m in rows)/
            sum(m["disposable_income_total_cents"] for m in rows) if
            sum(m["disposable_income_total_cents"] for m in rows) else None),
        last100_income_cents=mean(m["disposable_income_total_cents"] for m in last),
        last100_sales_cents=mean(m["sales_cents"] for m in last),
        last100_wages_cents=mean(m["wages_cents"] for m in last),
        last100_dividends_cents=mean(m["dividends_cents"] for m in last))
    return dict(config=c.to_dict(),summary=summary,runtime=runtime(),metrics=rows,rolling30=windows)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed",type=int,choices=SEEDS,required=True)
    parser.add_argument("--arm",choices=ARMS,required=True)
    parser.add_argument("--output",type=Path,required=True)
    a = parser.parse_args()
    if a.output.exists():
        raise ValueError("require new output")
    result = run(a.seed,a.arm)
    atomic_json(a.output,result)
    print("E8B_RESULT "+canonical(result["summary"]).decode(),flush=True)

if __name__ == "__main__":
    main()

# Requalification F1: historical basis repair in engine.
