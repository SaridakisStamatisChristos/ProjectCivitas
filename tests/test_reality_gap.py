import copy
import dataclasses
import random

import pytest

from civitas import monetary_ledger as ml
from civitas.reality_gap import load_targets, markdown, measure, report, stylized_facts, target_value, validate_targets


def period(c=600, g=200, i=200, inv=0, unemployed=6, labor=100, employed=None, output=None, cpi=100,
           receipts=470, expenses=500, balance=-30, debt=3500, loans=2600, broad=4300, reserves=1300,
           saving=145, income=1000, gini=0.7):
    employed = labor - unemployed if employed is None else employed
    return {
        "macro_reference_consumption_cents": c, "macro_reference_government_consumption_cents": g,
        "macro_reference_capital_formation_cents": i, "macro_reference_inventory_change_cents": inv,
        "macro_reference_net_output_cents": c + g + i + inv if output is None else output,
        "macro_nominal_final_use_ex_inventory_cents": c + g + i,
        "total_unemployed": unemployed, "total_employed": employed, "employed": employed, "labor_force": labor,
        "public_cash_statement": {"receipts": {"tax": receipts}, "expenses": {"wages": expenses}, "interest_paid": 0},
        "fiscal_monetary_regime": {"indicators": {"overall_cash_balance": balance, "gross_debt": debt}},
        "firm_loan_liabilities_cents": loans, "broad_money_cents": broad, "bank_reserves_cents": reserves,
        "macro_disposable_income_less_consumption_cents": saving, "disposable_income_total_cents": income,
        "modeled_net_worth_gini": gini, "price_indices": {"cpi_inflation_bps": cpi},
    }


def test_packaged_targets_have_provenance_and_derived_values():
    data = load_targets()
    assert target_value(data, "unemployment_rate") == 0.065
    absorption = 2193.5 + 891.9 + 882.2 + 10.5
    assert target_value(data, "consumption_share_of_absorption") == pytest.approx(2193.5 / absorption)
    assert target_value(data, "broad_money_to_annual_output") == pytest.approx(17717.3 / (4 * 4125.8))
    assert target_value(data, "labour_share") is None


@pytest.mark.parametrize("mutate", [
    lambda d: d["raw"]["gdp_q2_2026_eur_bn"].update(source="nowhere"),
    lambda d: d["targets"]["unemployment_rate"].update(source="nowhere"),
    lambda d: d["targets"]["labour_share"].pop("reason"),
    lambda d: d["targets"]["unemployment_rate"].update(band=[0.2, 0.1]),
    lambda d: d["targets"]["consumption_share_of_absorption"].update(derive=["missing", "absorption"]),
])
def test_targets_without_provenance_are_rejected(mutate):
    data = copy.deepcopy(load_targets())
    mutate(data)
    with pytest.raises(ValueError):
        validate_targets(data)


def test_hand_worked_quarterly_economy():
    rows = [period() for _ in range(4)]
    m = measure(rows, periods_per_year=4)
    assert m["consumption_share_of_absorption"] == (0.6, None)
    assert m["government_consumption_share_of_absorption"] == (0.2, None)
    assert m["unemployment_rate"] == (0.06, None)
    assert m["government_revenue_share"] == (0.47, None)
    assert m["government_balance_share"] == (-0.03, None)
    # annual nominal output = 4 periods x 1000 per period
    assert m["government_debt_to_annual_output"] == (3500 / 4000, None)
    assert m["nfc_debt_to_annual_output"] == (2600 / 4000, None)
    assert m["household_gross_saving_rate"] == (0.145, None)
    assert m["annual_consumer_inflation"][0] == pytest.approx(1.01 ** 4 - 1)
    assert m["household_debt_to_income"] == (None, "not modelled")
    assert m["policy_rate_deposit_facility"] == (None, "not comparable")
    rep = report(rows)
    assert rep["targets"]["unemployment_rate"]["status"] == "inside"
    assert rep["targets"]["household_debt_to_income"]["status"] == "not_modelled"
    assert rep["targets"]["labour_share"]["status"] == "unsourced"
    assert sum(rep["counts"].values()) == len(rep["targets"])
    assert "| unemployment_rate |" in markdown(rep)


def test_time_unit_changes_stock_flow_ratios_only():
    rows = [period() for _ in range(12)]
    quarterly, monthly = measure(rows, periods_per_year=4), measure(rows, periods_per_year=12)
    assert quarterly["unemployment_rate"] == monthly["unemployment_rate"]
    assert monthly["government_debt_to_annual_output"][0] == pytest.approx(3500 / 12000)


def test_undefined_cases_are_explicit_not_zero():
    rows = [period(c=0, g=0, i=0, inv=0, unemployed=0, labor=0, employed=0, income=0, saving=0)]
    m = measure(rows, periods_per_year=1)
    assert m["consumption_share_of_absorption"] == (None, "zero denominator")
    assert m["unemployment_rate"] == (None, "zero labour force")
    assert m["government_debt_to_annual_output"] == (None, "zero denominator")
    assert m["household_gross_saving_rate"][0] is None
    rows = [period(), {**period(), "price_indices": {"cpi_inflation_bps": None}}]
    assert measure(rows, periods_per_year=2)["annual_consumer_inflation"] == (None, "missing CPI period")
    rep = report(rows, periods_per_year=2)
    assert rep["targets"]["annual_consumer_inflation"]["status"] == "undefined"


def test_negative_saving_and_outside_band_are_reported_not_hidden():
    rep = report([period(saving=-500, unemployed=90) for _ in range(4)])
    assert rep["targets"]["household_gross_saving_rate"]["status"] == "outside"
    assert rep["targets"]["unemployment_rate"]["gap"] == pytest.approx(0.9 - 0.065)


def test_stylized_facts_on_known_cycle():
    rows = []
    for t in range(30):
        wave = (t % 4) - 1.5
        rows.append(period(c=int(600 + 5 * wave), i=int(200 + 40 * wave), unemployed=int(10 - 2 * wave)))
    facts = stylized_facts(rows)
    assert facts["investment_more_volatile_than_output"]["status"] == "holds"
    assert facts["consumption_less_volatile_than_output"]["status"] == "holds"
    assert facts["unemployment_countercyclical_okun"]["status"] == "holds"
    assert facts["investment_procyclical"]["status"] == "holds"
    assert stylized_facts(rows[:10])["employment_procyclical"]["status"] == "insufficient"


def test_warmup_and_window_validation():
    with pytest.raises(ValueError):
        report([period()], warmup=1)
    with pytest.raises(ValueError):
        measure([period()], periods_per_year=0)


def test_ledger_position_fast_path_equals_asdict():
    rng = random.Random(5)
    for n in range(200):
        inst = ml.Instrument(id=f"i{n}", kind=rng.choice(sorted(ml.INSTRUMENT_KINDS)), currency="CIV",
                             creditor="a", debtor="b", opened_step=rng.randrange(9),
                             maturity_step=rng.choice([None, 5, 12]), rate_bps=rng.randrange(500),
                             priority=rng.randrange(3), provenance=rng.choice(["scenario", "engine"]))
        fast = {name: getattr(inst, name) for name in ml._INSTRUMENT_FIELDS}
        assert fast == dataclasses.asdict(inst)
        assert list(fast) == list(dataclasses.asdict(inst))
    assert ml._INSTRUMENT_FIELDS == tuple(f.name for f in dataclasses.fields(ml.Instrument))


def test_ledger_copy_and_records_match_reference_semantics():
    import copy as _copy
    import sys
    sys.path.insert(0, 'tools/qualification')
    import fiscal_transmission as F
    from civitas.engine import Simulation
    from civitas.world_genesis import state_fingerprint
    s = Simulation(dict(F.cases(13, 5))['control'])
    for _ in range(5):
        s.step()
    ledger = s.state.deposit_bridge.ledger
    for e in ledger.events:
        assert ml.event_record(e) == dataclasses.asdict(e) == ml.record(e)
    clone = _copy.deepcopy(s.state)
    assert state_fingerprint(clone) == state_fingerprint(s.state)
    copied = clone.deposit_bridge.ledger
    assert copied is not ledger and copied._events is not ledger._events and copied._balances is not ledger._balances
    before = state_fingerprint(s.state)
    copied._balances[next(iter(copied._balances))] += 1
    with pytest.raises(ValueError):
        state_fingerprint(clone)
    assert state_fingerprint(s.state) == before


def test_policy_rate_comparable_only_with_declared_scenario():
    from types import SimpleNamespace
    rows = [period() for _ in range(4)]
    assert report(rows)["targets"]["policy_rate_deposit_facility"]["status"] == "not_comparable"
    rep = report(rows, scenario=SimpleNamespace(central_bank_rate_bps=68, central_bank_enabled=True))
    assert rep["targets"]["policy_rate_deposit_facility"]["model"] == pytest.approx(1.0068 ** 4 - 1)
    assert rep["targets"]["policy_rate_deposit_facility"]["status"] == "inside"


def test_nominal_shares_count_public_wages_in_government_consumption():
    row = period()
    row.update(macro_nominal_consumption_cents=550, macro_nominal_government_consumption_cents=100,
               fiscal_public_wages_cents=120, macro_external_capital_purchase_cents=150,
               macro_own_capital_conversion_quote_cents=30, macro_nominal_government_investment_cents=50)
    m = measure([row])
    assert m["government_consumption_share_of_absorption"] == (220 / 1000, None)
    assert m["investment_share_of_absorption"] == (230 / 1000, None)
    assert m["consumption_share_of_absorption"] == (0.55, None)
