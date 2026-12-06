"""D5 matched synthetic financial systems experiment, including opening shocks."""
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import argparse,json,statistics,subprocess
import numpy as np
from civitas.engine import Simulation
from civitas.model import Scenario
from civitas.finance import CreditFlows,originate
from civitas.banking import BankConfig
from civitas.persistence import config_digest,checkpoint_save,checkpoint_load
from civitas.world_genesis import state_fingerprint

ROOT=Path(__file__).resolve().parents[1]
MODES=("no_credit","direct","bank")
TREATMENTS=("control","stress")
CHECKS=("money_discrepancy_cents","resource_discrepancy_units","goods_discrepancy_units","capital_discrepancy_units",
    "household_cashflow_discrepancy_cents","firm_cashflow_discrepancy_cents","loan_discrepancy_cents","firm_book_equity_discrepancy_cents",
    "interest_discrepancy_cents","bank_discrepancy_cents","fiscal_discrepancy_cents")

def configuration(seed,mode,treatment,population=1000,steps=12):
    c=Scenario.from_file(ROOT/"scenarios/production_network.json")
    bank=dict(initial_capital_cents=20000,owner_count=20,deposit_share_bps=3000,
        withdrawal_share_bps=0,reserve_bps=2000,capital_bps=1000,
        withdrawal_shock_step=3 if treatment=="stress" else None,withdrawal_shock_bps=10000) if mode=="bank" else None
    fiscal=dict(issues=[dict(step=0,cents=5000,term=4,rate_bps=100)],savings_share_bps=10000,
        transfer_budget_cents=500,recipient_fraction_bps=2000)
    return replace(c,name=f"financial_{mode}_{treatment}",population=population,steps=steps,seed=seed,
        initial_capital_units_per_firm=5,capital_investment_budget_share=0.1,
        credit_enabled=mode!="no_credit",credit_interest_bps=100 if mode!="no_credit" else None,
        credit_rate_shock_step=2 if mode!="no_credit" and treatment=="stress" else None,
        credit_rate_shock_bps=2000 if mode!="no_credit" and treatment=="stress" else None,
        credit_term_periods=4,credit_repayment_fraction=0.0,credit_firm_cash_reserve_cents=0,
        household_savings_rate=0.1,savings_essential_sector="final",credit_lender_savings_share=0.25,banking=bank,fiscal=fiscal)

def anchor(c):
    s=Simulation(c)
    for h,v in enumerate(s.state.household_cash):
        s.state.transfer("household",h,"savings",h,int(v)//4,"opening_savings")
    # Ignore only the explicitly different optional financial modules/ID
    # counters; compare every shared stock, legal registry and RNG exactly.
    shared=deepcopy(s.state);shared.bank=None;shared.next_loan_id=None
    shared.financial_events=[];shared.bank_events=[]
    fingerprint=sha256((state_fingerprint(shared)+json.dumps(s.rng.bit_generator.state,sort_keys=True)).encode()).hexdigest()
    return s,fingerprint

def inject(sim,principal,stress):
    s=sim.state;c=sim.scenario
    f=0;peer=1
    if not s.firm_active[f] or not s.firm_active[peer]:raise AssertionError("engineered borrower or peer unavailable")
    before=s.total_money()
    s.transaction_events=[];s.journal={};s.financial_events=[]
    ids=[]
    if c.credit_enabled:
        old=s.next_loan_id
        caps=s.household_savings.copy()
        originate(s,f,principal,caps,CreditFlows.empty(s),rate_bps=c.credit_rate_at(s.step),
            term_periods=c.credit_term_periods,bank_config=BankConfig.from_dict(c.banking) if c.banking is not None else None)
        ids=[l.instrument_id for l in s.loans if l.instrument_id>=old]
        assert ids and all(l.rate_bps==c.credit_rate_at(s.step) for l in s.loans if l.instrument_id in ids)
    if stress:
        s.transfer("firm",f,"firm",peer,int(s.firm_cash[f]),"engineered_cash_reallocation")
    assert s.total_money()==before
    s.validate_dimensions(c);s.validate()
    return dict(step=s.step,principal=principal if c.credit_enabled else 0,ids=ids,stress=stress,
        transfers=deepcopy(s.transaction_events),financial=deepcopy(s.financial_events),base_money=before)

def run(seed,mode,treatment,population=1000,steps=12):
    c=configuration(seed,mode,treatment,population,steps);sim,fingerprint=anchor(c)
    rows=[];shocks=[]
    for i in range(steps):
        if i==1 and c.credit_enabled:shocks.append(inject(sim,1000,False))
        if i==2:
            shocks.append(inject(sim,20000 if treatment=="stress" else 1000,treatment=="stress"))
            if c.credit_enabled and treatment=="stress":
                ids=shocks[0]["ids"]
                assert all(l.rate_bps==100 for l in sim.state.loans if l.instrument_id in ids),"existing contracts repriced"
        p=sim.step();m=p.metrics
        for key in CHECKS:
            if key in m and m[key]!=0:raise AssertionError(f"{mode}/{treatment}/{i}: {key} {m[key]}")
        assert all(v==0 for v in m["commodity_discrepancies"].values())
        assert all(v==0 for v in m["environment_discrepancies"].values())
        assert p.book_balance_report["book_equity_discrepancy_cents"]==0
        assert m["base_money_cents"]==sim.state.initial_total_money
        rows.append(dict(metrics=m,transactions=p.transactions,noncash=p.noncash_transactions,physical=p.physical_transactions,
            financial=p.financial_transactions,bank=p.bank_transactions,fiscal=p.fiscal_transactions,
            lifecycle=p.lifecycle_transactions,identity=p.firm_identity_transactions,book=p.book_balance_report))
    if mode=="no_credit":assert not any(r["metrics"]["loan_origination_cents"] or r["metrics"]["loan_defaults_cents"] for r in rows)
    if mode!="no_credit" and treatment=="stress":assert sum(r["metrics"]["loan_defaults_cents"] for r in rows)>0
    return dict(seed=seed,mode=mode,treatment=treatment,config=c.to_dict(),config_sha256=config_digest(c),initial_common_sha256=fingerprint,
        shocks=shocks,periods=rows,totals={
            "production":sum(r["metrics"]["production_units"] for r in rows),
            "originations":sum(r["metrics"]["loan_origination_cents"] for r in rows)+sum(x["principal"] for x in shocks),
            "repayments":sum(r["metrics"]["loan_repayment_cents"] for r in rows),
            "principal_defaults":sum(r["metrics"]["loan_defaults_cents"] for r in rows),
            "interest_paid":sum(r["metrics"].get("interest_paid_cents",0) for r in rows),
            "interest_defaults":sum(r["metrics"].get("interest_defaulted_cents",0) for r in rows),
            "deposit_haircuts":sum(r["metrics"].get("bank_deposit_haircuts_cents",0) for r in rows),
            "max_pending_withdrawals":max(r["metrics"].get("bank_pending_withdrawals_cents",0) for r in rows),
            "closures":sum(r["metrics"]["firm_liquidations"] for r in rows),
            "fiscal_issued":sum(r["metrics"]["fiscal_bond_issuance_cents"] for r in rows),
            "fiscal_default":sum(r["metrics"]["fiscal_principal_default_cents"]+r["metrics"]["fiscal_coupon_default_cents"] for r in rows)})

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--seeds",type=int,default=4)
    parser.add_argument("--population",type=int,default=1000)
    parser.add_argument("--periods",type=int,default=12)
    args=parser.parse_args()
    if args.seeds<1 or args.population<400 or args.periods<8:parser.error("invalid financial workload")
    args.output.mkdir(parents=True,exist_ok=True)
    cases=[run(seed,mode,treatment,args.population,args.periods) for seed in range(1,args.seeds+1)
           for treatment in TREATMENTS for mode in MODES]
    for seed in range(1,args.seeds+1):
        assert len({x["initial_common_sha256"] for x in cases if x["seed"]==seed})==1
    raw=(json.dumps(cases,sort_keys=True,separators=(",",":"),allow_nan=False)+"\n").encode()
    (args.output/"cases.json").write_bytes(raw)
    groups={}
    for treatment in TREATMENTS:
        for mode in MODES:
            group=[x for x in cases if x["mode"]==mode and x["treatment"]==treatment]
            groups[f"{treatment}/{mode}"]={k:sum(x["totals"][k] for x in group) for k in group[0]["totals"]}
    summary=dict(source_sha=subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip(),
        simulations=len(cases),population=args.population,seeds=args.seeds,audited_periods=len(cases)*args.periods,
        accounting_discrepancies=0,case_sha256=sha256(raw).hexdigest(),groups=groups,
        paired_mean_production_delta={f"{t}/{m}":statistics.mean(
            next(x["totals"]["production"] for x in cases if x["seed"]==seed and x["mode"]==m and x["treatment"]==t)-
            next(x["totals"]["production"] for x in cases if x["seed"]==seed and x["mode"]=="no_credit" and x["treatment"]==t)
            for seed in range(1,args.seeds+1)) for t in TREATMENTS for m in MODES[1:]},
        caveat="Synthetic matched physical opening and RNG, model-specific funding/behavior; engineered loan and cash stress not empirical bank failure frequency.")
    (args.output/"summary.json").write_text(json.dumps(summary,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(summary,indent=2))
if __name__=="__main__":main()
