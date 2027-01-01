"""Opt-in version 1 chronology of actual core economic execution.

Phase marks are emitted at the engine's execution boundaries, not inferred
from final observations. Event offsets are zero-based, half-open per stream;
they do not imply an ordering between events within different streams.
Periods use opening step t and closing step t+1, in abstract model time.
"""
from civitas.balance_sheet import capture_book_snapshot
from civitas.orchestration import digest

PHASES = (
    "fiscal_opening", "firm_entry", "bank_funding", "debt_service",
    "physical_opening", "depreciation_and_renewal", "labor_and_payroll",
    "production_and_procurement", "fiscal_redistribution",
    "household_consumption", "capital_investment", "distributions_and_savings",
    "resolution", "reprice_and_forecast",
)
STREAMS = {
    "cash": "transaction_events", "noncash": "noncash_events",
    "physical": "physical_events", "financial": "financial_events",
    "bank": "bank_events", "fiscal": "fiscal_events",
    "lifecycle": "lifecycle_events", "identity": "firm_identity_events",
}


def stocks(state, book):
    return {
        "book": book.totals(),
        **({"central_bank":state.deposit_bridge.central_bank().statement()}
           if state.deposit_bridge is not None and state.deposit_bridge.central_bank_enabled else {}),
        "firm_quotes_cents": [int(v) for v in state.prices],
        "firm_legal_ids": list(state.firm_registry.active_ids) if state.firm_registry is not None else None,
        "firm_inventory_units": [int(v) for v in state.inventory],
        "firm_capital_units": [int(v) for v in state.firm_capital],
        "environment_stocks": dict(state.environment.stocks) if state.environment is not None else {},
        "cumulative_goods_converted": [int(v) for v in state.cumulative_capital_goods_converted],
        "cumulative_inventory_scrapped": [int(v) for v in state.cumulative_inventory_liquidated],
        "cumulative_input_waste": list(state.logistics.wasted) if state.logistics is not None else [0]*len(state.cumulative_output),
    }


class MacroChronology:
    def __init__(self, state, scenario, opening_book, digests=True):
        self.digest = digest if digests else lambda events: None
        self.state, self.scenario, self.step = state, scenario, state.step
        self.opening = stocks(state, opening_book)
        phases=PHASES
        if scenario.public_budget is not None:
            i=phases.index("production_and_procurement")+1
            phases=phases[:i]+("government_payroll",)+phases[i:]
            i=phases.index("household_consumption")+1
            phases=phases[:i]+("government_procurement",)+phases[i:]
        self.expected_phases=phases+(("central_bank_settlement",) if scenario.central_bank_enabled else ())
        self.offsets = {key: 0 for key in STREAMS}
        self.phases = []
        self.monetary_start = state.deposit_bridge.ledger.next_sequence if state.deposit_bridge is not None else None
        self.monetary_offset = self.monetary_start
        if any(getattr(state, name) for name in STREAMS.values()):
            raise AssertionError("macro chronology must start with empty event streams")

    def mark(self, phase):
        if len(self.phases) >= len(self.expected_phases) or self.expected_phases[len(self.phases)] != phase:
            raise AssertionError("macro phase order violated")
        ranges = {}
        for key, name in STREAMS.items():
            events = getattr(self.state, name)
            start, stop = self.offsets[key], len(events)
            if stop < start:
                raise AssertionError("macro event stream truncated")
            ranges[key] = {"start": start, "stop": stop, "sha256": self.digest(events[start:stop])}
            self.offsets[key] = stop
        if self.monetary_start is not None:
            stop=self.state.deposit_bridge.ledger.next_sequence
            ranges["monetary"]={"start":self.monetary_offset-self.monetary_start,
                                 "stop":stop-self.monetary_start,
                                 "sha256":self.digest(self.state.deposit_bridge.event_slice(self.monetary_offset)) if self.digest is digest else None}
            self.monetary_offset=stop
        self.phases.append({"phase": phase, "at_step": self.step, "streams": ranges})

    def finish(self):
        if tuple(p["phase"] for p in self.phases) != self.expected_phases or self.state.step != self.step + 1:
            raise AssertionError("incomplete macro period")
        if any(self.offsets[key] != len(getattr(self.state, name)) for key, name in STREAMS.items()):
            raise AssertionError("unassigned macro events")
        if self.monetary_start is not None and self.monetary_offset!=self.state.deposit_bridge.ledger.next_sequence:
            raise AssertionError("unassigned monetary journal events")
        return {
            "schema_version": 1, "opening_step": self.step, "closing_step": self.state.step,
            "new_credit_rate_bps": self.scenario.credit_rate_at(self.step),
            "opening": self.opening,
            "closing": stocks(self.state, capture_book_snapshot(self.state, self.scenario)),
            "phases": self.phases,
        }
