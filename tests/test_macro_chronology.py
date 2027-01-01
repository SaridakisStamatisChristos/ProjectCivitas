"""Chronology is instrumented at actual engine boundaries and replayable."""
from dataclasses import replace
import hashlib
import json
import pytest
from civitas.engine import Simulation
from civitas.persistence import checkpoint_save, checkpoint_load
from civitas.macro_chronology import PHASES
from test_integrated_macro_foundation import config
from test_banking import bank_world
from test_fiscal import config as fiscal_config

FIELDS = {"cash": "transactions", "noncash": "noncash_transactions",
          "physical": "physical_transactions", "financial": "financial_transactions",
          "bank": "bank_transactions", "fiscal": "fiscal_transactions",
          "lifecycle": "lifecycle_transactions", "identity": "firm_identity_transactions"}


def event_slice(p, phase, stream):
    record = next(x for x in p.metrics["macro_chronology"]["phases"] if x["phase"] == phase)
    span = record["streams"][stream]
    return getattr(p, FIELDS[stream])[span["start"]:span["stop"]]


def check_spans(p):
    observation = p.metrics["macro_chronology"]
    assert tuple(row["phase"] for row in observation["phases"]) == PHASES
    for channel, field in FIELDS.items():
        cursor = 0
        events = getattr(p, field)
        for row in observation["phases"]:
            assert row["at_step"] == observation["opening_step"]
            span = row["streams"][channel]
            assert span["start"] == cursor <= span["stop"]
            payload = json.dumps(events[cursor:span["stop"]], sort_keys=True,
                                 separators=(",", ":"), allow_nan=False).encode()
            assert hashlib.sha256(payload).hexdigest() == span["sha256"]
            cursor = span["stop"]
        assert cursor == len(events)


def test_hand_calculated_opening_and_dated_coupon():
    c = replace(bank_world(deposit_share_bps=1000).scenario,
                integrated_macro_version=1, fiscal=fiscal_config())
    s = Simulation(c)
    s.state.transfer("household", 0, "savings", 0, 100, "opening_savings")
    p = s.step()
    check_spans(p)
    o = p.metrics["macro_chronology"]
    assert o["opening"]["book"]["household_savings_cents"] == 100
    assert o["opening"]["book"]["government_cash_cents"] == 0
    assert o["closing"]["book"]["government_bond_principal_cents"] == 100
    assert o["closing"]["book"]["government_cash_cents"] == 100
    assert o["closing"]["book"]["bank_deposit_liabilities_cents"] == 1170
    assert o["closing"]["book"]["bank_reserves_cents"] == 1370
    assert sum(x["cents"] for x in event_slice(p, "fiscal_opening", "cash")) == 100
    assert sum(x["cents"] for x in event_slice(p, "bank_funding", "cash")) == 1370
    assert not event_slice(p, "debt_service", "cash")
    q = s.step()
    check_spans(q)
    assert q.metrics["macro_chronology"]["opening"] == o["closing"]
    assert q.metrics["fiscal_coupon_payment_cents"] == 10
    assert sum(x["cents"] for x in event_slice(q, "fiscal_opening", "cash")) == 10


def test_dated_rate_and_complete_replay(tmp_path):
    c = replace(config(), credit_rate_shock_step=3, credit_rate_shock_bps=1700)
    s = Simulation(c)
    p = s.step()
    check_spans(p)
    assert p.metrics["macro_chronology"]["new_credit_rate_bps"] == 1000
    assert p.metrics["macro_chronology"]["opening_step"] == 0
    path = tmp_path / "macro.npz"
    checkpoint_save(path, c, s.state, s.rng.bit_generator.state)
    cfg, state, rng = checkpoint_load(path)
    other = Simulation(cfg, state=state, rng_state=rng)
    last = p.metrics["macro_chronology"]["closing"]
    for t in range(1, 8):
        p, q = s.step(), other.step()
        check_spans(p)
        assert p.metrics == q.metrics
        observation = p.metrics["macro_chronology"]
        assert observation["opening"] == last
        assert observation["new_credit_rate_bps"] == (1000 if t < 3 else 1700)
        assert observation["closing_step"] == t + 1
        last = observation["closing"]
    assert s.rng.bit_generator.state == other.rng.bit_generator.state


def test_opt_in_changes_observation_not_dynamics():
    c = config()
    a, b = Simulation(c), Simulation(replace(c, integrated_macro_version=None))
    assert "integrated_macro_version" not in b.scenario.to_dict()
    for _ in range(5):
        p, q = a.step(), b.step()
        assert {k: v for k, v in p.metrics.items() if not k.startswith("macro_")} == q.metrics
        for field in FIELDS.values():
            assert getattr(p, field) == getattr(q, field)
    assert a.rng.bit_generator.state == b.rng.bit_generator.state
    for changes in ({"integrated_macro_version": True}, {"integrated_macro_version": 2},
                    {"transaction_trace": False}, {"cost_basis_accounting_enabled": False}):
        with pytest.raises(ValueError):
            replace(c, **changes).validate()
