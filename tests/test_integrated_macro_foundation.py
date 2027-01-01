"""Joint fixed-base institutional scenario, executed through the real engine.
No externally inserted loans, cash, inventory, or equilibrium requirements.
"""
from pathlib import Path
from dataclasses import replace
from copy import deepcopy
import pytest
from civitas.model import Scenario
from civitas.engine import Simulation
from civitas.persistence import checkpoint_save, checkpoint_load
from civitas.world_genesis import state_fingerprint

ROOT = Path(__file__).resolve().parents[1]
SCENARIO = ROOT / "scenarios" / "integrated_funded_economy_v1.json"


def config():
    import json
    return Scenario.from_dict(json.loads(SCENARIO.read_text(encoding="utf-8")))


def reconcile(sim, period, opening_ore):
    s, m = sim.state, period.metrics
    # Deliberately reconstruct the base from actual currency compartments;
    # neither loan assets nor redeemable deposit claims are physical currency.
    base = sum(map(int, s.household_cash)) + sum(map(int, s.household_savings))
    base += sum(map(int, s.firm_cash)) + int(s.gov_cash) + s.bank.reserves
    assert base == s.initial_total_money == m["base_money_cents"]
    deposits = sum(s.bank.deposits)
    assert m["broad_money_cents"] == base - s.gov_cash - s.bank.reserves + deposits
    bank_loans = [loan for loan in s.loans if loan.lender_household == -1]
    bank_principal = sum(loan.outstanding_cents for loan in bank_loans)
    bank_interest = sum(loan.interest_cents for loan in bank_loans)
    assert m["bank_book_equity_cents"] == s.bank.reserves + bank_principal + bank_interest - deposits
    assert sum(map(int, s.firm_loan_liabilities_cents)) == sum(loan.outstanding_cents for loan in s.loans)
    assert m["government_bond_principal_cents"] == sum(b.principal for b in s.fiscal.bonds)
    assert m["government_coupon_payable_cents"] == sum(b.coupon for b in s.fiscal.bonds)
    assert m["environment_regenerated"]["ore"] == 0
    assert m["environment_stocks"]["ore"] == opening_ore - m["environment_extracted"]["ore"]
    assert m["environment_stocks"]["ore"] >= 0
    assert all(v == 0 for v in m["environment_discrepancies"].values())
    for key in ("money_discrepancy_cents", "goods_discrepancy_units",
                "loan_discrepancy_cents", "interest_discrepancy_cents",
                "firm_cashflow_discrepancy_cents", "firm_book_equity_discrepancy_cents"):
        assert m[key] == 0, key


def test_integrated_funded_engine_and_restart(tmp_path):
    c = config()
    sim = Simulation(c)
    opening_ore = 180
    trace = []
    for _ in range(12):
        p = sim.step()
        reconcile(sim, p, opening_ore)
        opening_ore = p.metrics["environment_stocks"]["ore"]
        trace.append(p.metrics)
    path = tmp_path / "integrated.npz"
    checkpoint_save(path, c, sim.state, sim.rng.bit_generator.state)
    cfg, state, rng = checkpoint_load(path)
    other = Simulation(cfg, state=state, rng_state=rng)
    for _ in range(12):
        p, q = sim.step(), other.step()
        reconcile(sim, p, opening_ore)
        opening_ore = p.metrics["environment_stocks"]["ore"]
        assert p.metrics == q.metrics
        for field in ("physical_transactions", "financial_transactions", "bank_transactions", "fiscal_transactions"):
            assert getattr(p, field) == getattr(q, field)
        assert state_fingerprint(sim.state) == state_fingerprint(other.state)
        assert sim.rng.bit_generator.state == other.rng.bit_generator.state
        trace.append(p.metrics)
    # Activity gates prove this is an integration exercise, not a prosperous
    # economy requirement. Unemployment, depletion and default remain valid.
    fields = ("bank_deposits_cents", "bank_loan_origination_cents", "interest_accrued_cents",
              "government_tax_revenue_cents", "fiscal_bond_issuance_cents",
              "intermediate_purchases_cents", "production_units")
    observed = {k: sum(row[k] for row in trace) for k in fields}
    print("INTEGRATED_FUNDED_ACTIVITY", observed, "ore_remaining", opening_ore)
    for key, value in observed.items():
        assert value > 0, key


def test_incompatible_contracts_are_rejected():
    c = config()
    for changes in ({"credit_interest_bps": None}, {"credit_enabled": False},
                    {"cost_basis_accounting_enabled": False},
                    {"firm_identity_mode": "fixed_slot"}, {"commodity_catalog": None}):
        with pytest.raises(ValueError):
            replace(c, **changes).validate()
    bad = deepcopy(c.production_network)
    bad["environment"]["resources"][0]["rate_bps"] = 100
    # Nonrenewable resources may never quietly receive renewal.
    with pytest.raises(ValueError):
        replace(c, production_network=bad).validate()


def test_disabled_mode_repeatable():
    c = replace(config(), banking=None, fiscal=None, credit_interest_bps=None)
    a, b = Simulation(c), Simulation(c)
    for _ in range(4):
        assert a.step().metrics == b.step().metrics
    assert a.state.bank is None and a.state.fiscal is None
    assert state_fingerprint(a.state) == state_fingerprint(b.state)
