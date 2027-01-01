"""Quick mode leaves out audits, never results."""
import pytest

from civitas.engine import Simulation
from civitas.euro_area_genesis import scenario
from civitas.world_genesis import state_fingerprint


def economy():
    return scenario(seed=7, households=60, firms_per_sector=4, steps=12, closure=True)


def test_same_results_with_audits_every_quarter_or_every_fifth():
    full, quick = Simulation(economy()), Simulation(economy(), audit_every=5, history_audit_every=5)
    for _ in range(8):
        a, b = full.step(), quick.step()
        a.metrics.pop("macro_chronology"), b.metrics.pop("macro_chronology")
        assert a.metrics == b.metrics and a.transactions == b.transactions and a.physical_transactions == b.physical_transactions
    assert state_fingerprint(full.state) == state_fingerprint(quick.state)
    quick.verify_history()


def test_failed_quick_quarter_stops_the_simulation(monkeypatch):
    s = Simulation(economy(), audit_every=5)
    s.step()
    monkeypatch.setattr(s, "_step", lambda: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        s.step()
    monkeypatch.undo()
    with pytest.raises(RuntimeError):
        s.step()


def test_audited_quarter_still_notices_tampering():
    s = Simulation(economy(), audit_every=2)
    s.step()
    s.step()
    s.state.household_cash[0] += 1
    with pytest.raises(ValueError):
        s.step()


def test_ledger_selections_match_full_positions():
    s = Simulation(economy())
    for _ in range(4):
        s.step()
        ledger = s.state.deposit_bridge.ledger
        rows = ledger.positions()
        assert [r["id"] for r in rows] == sorted(ledger._instruments) and all(r == ledger.position(r["id"]) for r in rows)
        assert ledger.select(kind="loan", status="open") == tuple(r for r in rows if r["kind"] == "loan" and r["status"] == "open")
        assert ledger.select(prefix="firm:") == tuple(r for r in rows if r["id"].startswith("firm:"))
        kinds = {e.kind for e in ledger.events}
        assert all(ledger.events_of(k) == tuple(e for e in ledger.events if e.kind == k) for k in kinds)
