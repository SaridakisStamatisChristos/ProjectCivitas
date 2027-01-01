from dataclasses import replace
import json
import pytest
from civitas import sdk
from civitas.cli import main
from civitas.engine import Simulation
from civitas.macro_observation import transaction_flows
from civitas.observatory import inspect
from test_production_network import scenario
from test_integrated_macro_foundation import config


def test_transaction_table_separates_financing_and_intermediates():
    # Independent table: 120 consumer, 70 inputs, 90 external capital,
    # 40 imputed own capital, 20 internal savings, 200 loan, 50 payroll.
    events = [{"reason": reason, "cents": cents} for reason, cents in
              [("sale", 120), ("intermediate_purchase", 70), ("capital_purchase", 90),
               ("savings_deposit", 20), ("bank_loan_origination", 200), ("wages", 50)]]
    physical = [{"kind": "convert_capital", "supplier": 1, "buyer": 2, "price_cents": 90},
                {"kind": "convert_capital", "supplier": 1, "buyer": 1, "price_cents": 40}]
    f = transaction_flows(events, physical)
    assert f["macro_nominal_final_use_ex_inventory_cents"] == 250
    assert f["macro_market_purchase_cash_cents"] == 280
    assert f["macro_gross_cash_transfer_cents"] == 550
    assert f["macro_savings_internal_transfer_cents"] == 20
    assert f["macro_own_capital_conversion_quote_cents"] == 40


def test_reference_input_output_bridge():
    c = replace(scenario(), integrated_macro_version=1)
    s = Simulation(c)
    s.state.skills.fill(1)
    a, b, d = s.run(3)
    assert a.metrics["macro_reference_gross_output_cents"] == 20
    assert a.metrics["macro_reference_intermediate_use_cents"] == 0
    assert a.metrics["macro_reference_inventory_change_cents"] == 20
    assert b.metrics["macro_reference_intermediate_use_cents"] == 20
    assert d.metrics["macro_reference_intermediate_use_cents"] >= 40
    for p in (a, b, d):
        m = p.metrics
        assert m["macro_reference_net_output_cents"] == (
            m["macro_reference_consumption_cents"] + m["macro_reference_capital_formation_cents"]
            + m["macro_reference_inventory_change_cents"] + m["macro_reference_goods_losses_cents"])
        assert m["macro_reference_net_output_cents"] == m["macro_reference_gross_output_cents"] - m["macro_reference_intermediate_use_cents"]


def test_zero_money_turnover_and_sector_accounts():
    c = replace(scenario(), integrated_macro_version=1,
                initial_household_cash_cents=0, initial_firm_cash_cents=0)
    p = Simulation(c).step().metrics
    assert p["macro_base_money_cents"] == 0
    assert p["macro_market_turnover_ratio"] is None
    assert p["macro_accounts"]["turnover_undefined_reason"] == "zero mean broad money"
    s = Simulation(config())
    p = s.step().metrics
    for sector in ("households", "nonfinancial_firms", "commercial_bank", "treasury"):
        book = p["macro_accounts"]["closing"][sector]
        assert book["assets_cents"] - book["liabilities_cents"] == book["equity_cents"]
    assert p["macro_base_money_cents"] == s.state.initial_total_money
    assert p["macro_broad_money_cents"] == p["broad_money_cents"]


def test_macro_sdk_cli_observatory(tmp_path):
    root = tmp_path/"run"
    sdk.run(config(), root, steps=4)
    assert sdk.audit_run(root)["exact_replay"]
    report = inspect(root)
    assert len(report["observations"]) == 4 and report["timeline"]
    assert "macro_accounts" in report["observations"][-1]
    out = tmp_path/"observatory"
    assert main(["observatory", "--run", str(root), "--output", str(out), "--no-figures"]) == 0
    assert json.loads((out/"observatory.json").read_text())["runs"][0] == report
    assert (out/"macro_reference_net_output_cents.csv").is_file()


def test_reference_price_comparisons_reject_incompatible_baskets(tmp_path):
    from civitas.visualization import from_runs
    c=replace(scenario(),integrated_macro_version=1)
    different=replace(c,sectors=(replace(c.sectors[0],price_cents=11),*c.sectors[1:]))
    left,right=tmp_path/"left",tmp_path/"right"
    sdk.run(c,left,steps=2)
    sdk.run(different,right,steps=2)
    metric="macro_reference_net_output_cents"
    with pytest.raises(ValueError,match="fixed-reference"):
        sdk.compare_runs(left,right,metric)
    with pytest.raises(ValueError,match="fixed-reference"):
        from_runs([left,right],metric)
    assert len(sdk.compare_runs(left,left,metric)["periods"])==2


def test_macro_observation_allows_bank_insolvency_and_noncash_default():
    from test_banking import bank_world, advance
    c = replace(bank_world(reserve_bps=0, capital_bps=0,
                           withdrawal_shock_step=1).scenario, integrated_macro_version=1)
    s = Simulation(c)
    s.step()
    advance(s, 3000)
    s.state.transfer("firm", 0, "household", 1, int(s.state.firm_cash[0]), "opening_stress")
    p = s.step()
    assert p.metrics["loan_defaults_cents"] == 3000
    assert p.metrics["bank_deposit_haircuts_cents"] == 2800
    assert p.journal["loan_default_noncash"]["cents"] == 3000
    assert p.metrics["macro_gross_cash_transfer_cents"] == sum(e["cents"] for e in p.transactions)
    assert p.metrics["macro_base_money_cents"] == s.state.initial_total_money
    assert p.metrics["loan_discrepancy_cents"] == 0
