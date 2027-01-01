"""Opt-in legal entity identities over bounded, reusable production slots.

IDs are monotonic within a simulation and never reused. Each record describes
the half-open activity interval [opened_step, closed_step). Cash and physical
ledgers still reconcile the deterministic slot indexes; registry evidence
identifies the legal person occupying each slot during the period.
"""
from __future__ import annotations
from dataclasses import dataclass, replace, asdict
from typing import TYPE_CHECKING
from civitas.numeric import I64_MAX

if TYPE_CHECKING:
    from civitas.state import State
    from civitas.model import Scenario

@dataclass(frozen=True)
class FirmIdentity:
    firm_id: int
    slot: int
    sector: int
    region: int
    opened_step: int
    closed_step: int | None
    owners: tuple[int, ...]
    capitalization_cents: int
    origin: str
    subscription_cents: tuple[int,...] | None = None

    @property
    def ownership_shares(self)->tuple[tuple[int,int,int],...]:
        """Owner ID and exact rational share numerator/denominator."""
        return tuple((h,1,len(self.owners)) for h in self.owners)

    def to_dict(self) -> dict:
        data={**asdict(self),"owners":list(self.owners)}
        if self.subscription_cents is None:
            del data["subscription_cents"]
        else:
            data["subscription_cents"]=list(self.subscription_cents)
            data["ownership_shares"]=[list(row) for row in self.ownership_shares]
        return data

@dataclass
class FirmRegistry:
    records: list[FirmIdentity]
    active_ids: list[int | None]
    equity_history: list | None = None

    @classmethod
    def initial(cls, state: State, scenario: Scenario) -> FirmRegistry:
        if state.step != 0 or not all(state.firm_active) or state.loans:
            raise ValueError("identity initialization requires fresh firms, not reconstructed history")
        records = [
            FirmIdentity(slot, slot, slot // scenario.firms_per_sector,
                         (slot % scenario.firms_per_sector) % scenario.market_regions,
                         0, None, tuple(map(int,state.firm_owner_households[slot])),
                         int(state.firm_cash[slot]) + int(state.firm_inventory_basis_cents[slot]) +
                         int(state.firm_capital_basis_cents[slot]), "genesis")
            for slot in range(len(state.firm_cash))
        ]
        return cls(records, list(range(len(records))),[] if scenario.equity_market_policy is not None else None)

    def active_id(self, slot: int) -> int:
        if type(slot) is not int or not 0 <= slot < len(self.active_ids):
            raise ValueError("unknown firm slot")
        firm_id = self.active_ids[slot]
        if firm_id is None:
            raise ValueError("slot has no active legal firm")
        return firm_id

    def resolve(self, firm_id: int) -> int:
        """Resolve active legal ID to slot; old IDs cannot address a new firm."""
        if type(firm_id) is not int or not 0 <= firm_id < len(self.records):
            raise ValueError("unknown legal firm ID")
        record = self.records[firm_id]
        if record.closed_step is not None or self.active_ids[record.slot] != firm_id:
            raise ValueError("closed or stale legal firm ID")
        return record.slot

    def id_at_period(self, slot: int, period: int) -> int | None:
        """A completed period numbered 1 occupies interval [0,1)."""
        if type(slot) is not int or not 0 <= slot < len(self.active_ids) or type(period) is not int or period < 1:
            raise ValueError("invalid period or slot")
        for record in reversed(self.records):
            if (record.slot == slot and record.opened_step < period and
                    (record.closed_step is None or record.closed_step >= period)):
                return record.firm_id
        return None

    def open(self, slot: int, step: int, owners: tuple[int, ...], cents: int,
             *, subscriptions: tuple[int,...] | None = None) -> FirmIdentity:
        if type(slot) is not int or not 0 <= slot < len(self.active_ids):
            raise ValueError("unknown firm slot")
        if self.active_ids[slot] is not None or type(step) is not int or step < 1:
            raise ValueError("only a vacant slot may receive a new legal identity")
        if type(cents) is not int or not 0 < cents <= I64_MAX or not owners:
            raise ValueError("entry requires funded capitalization and owners")
        previous = self.records[slot]  # genesis record gives immutable slot location
        last = next(r for r in reversed(self.records) if r.slot == slot)
        if last.closed_step is None or step < last.closed_step:
            raise ValueError("new identity overlaps an existing legal identity")
        firm_id = len(self.records)
        if firm_id > I64_MAX:
            raise OverflowError("legal firm ID domain exhausted")
        if subscriptions is not None and (len(subscriptions)!=len(owners) or
                any(type(x) is not int or x<=0 for x in subscriptions) or sum(subscriptions)!=cents):
            raise ValueError("invalid equity subscriptions")
        record = FirmIdentity(firm_id,slot,previous.sector,previous.region,step,None,
                              owners,cents,"incorporation" if subscriptions is not None else "owner_recapitalization",subscriptions)
        self.records.append(record)
        self.active_ids[slot]=firm_id
        return record

    def close(self, slot: int, completed_step: int) -> FirmIdentity:
        firm_id = self.active_id(slot)
        old = self.records[firm_id]
        if type(completed_step) is not int or completed_step <= old.opened_step:
            raise ValueError("invalid exit timestamp")
        new = replace(old,closed_step=completed_step)
        self.records[firm_id]=new
        self.active_ids[slot]=None
        return new

    def validate(self, state: State, scenario: Scenario) -> None:
        count = len(state.firm_cash)
        if len(self.active_ids)!=count or len(self.records)<count:
            raise ValueError("invalid legal firm registry dimensions")
        # A slot can acquire at most one new identity per elapsed period.
        if len(self.records)>count*(state.step+1):
            raise ValueError("firm history exceeds bounded entry schedule")
        active = [None]*count
        previous = [None]*count
        for expected,record in enumerate(self.records):
            if not isinstance(record,FirmIdentity):
                raise ValueError("invalid firm identity record")
            numeric=(record.firm_id,record.slot,record.sector,record.region,record.opened_step,record.capitalization_cents)
            if any(type(x) is not int or x<0 for x in numeric):
                raise ValueError("invalid firm identity fields")
            if record.firm_id!=expected or not 0<=record.slot<count or record.opened_step>state.step:
                raise ValueError("nonmonotonic identity or invalid slot/time")
            slot=record.slot
            if (record.sector!=slot//scenario.firms_per_sector or
                    record.region!=(slot%scenario.firms_per_sector)%scenario.market_regions):
                raise ValueError("firm identity location differs from slot contract")
            if (type(record.owners) is not tuple or tuple(sorted(set(record.owners)))!=record.owners or
                    any(type(h) is not int or not 0<=h<len(state.household_cash) for h in record.owners)):
                raise ValueError("invalid firm identity owners")
            if record.closed_step is not None and (type(record.closed_step) is not int or
                    not record.opened_step<record.closed_step<=state.step):
                raise ValueError("invalid firm exit interval")
            prior=previous[slot]
            if expected<count:
                if slot!=expected or record.origin!="genesis" or record.opened_step!=0:
                    raise ValueError("invalid genesis identity")
            elif (prior is None or prior.closed_step is None or
                  record.opened_step<prior.closed_step or record.origin not in {"owner_recapitalization","incorporation"} or
                  not record.owners or not 0<record.capitalization_cents<=I64_MAX):
                raise ValueError("unfunded or overlapping identity history")
            if record.origin=="incorporation":
                if (scenario.firm_entry_mode!="incorporation_v1" or
                        not isinstance(record.subscription_cents,tuple) or
                        len(record.subscription_cents)!=len(record.owners) or
                        len(record.owners)!=scenario.incorporation_owner_count or
                        any(type(x) is not int or x<=0 for x in record.subscription_cents) or
                        sum(record.subscription_cents)!=record.capitalization_cents):
                    raise ValueError("invalid funded share subscriptions")
            elif record.subscription_cents is not None:
                raise ValueError("unexpected subscription record for legacy origin")
            if prior is not None and prior.closed_step is None:
                raise ValueError("legal identities overlap")
            previous[slot]=record
            active[slot]=record.firm_id if record.closed_step is None else None
        if any(x is not None and type(x) is not int for x in self.active_ids) or active!=self.active_ids:
            raise ValueError("active identity mapping disagrees with registry history")
        for slot,firm_id in enumerate(active):
            if bool(state.firm_active[slot]) != (firm_id is not None):
                raise ValueError("firm activity disagrees with legal identity")
            if scenario.equity_market_policy is None and tuple(map(int,state.firm_owner_households[slot]))!=previous[slot].owners:
                raise ValueError("ownership differs from registered identity")
        from civitas.equity_market import validate_history
        validate_history(state,scenario)

    def to_dict(self) -> dict:
        return {"schema_version":1,"active_ids":list(self.active_ids),
                "records":[r.to_dict() for r in self.records],**({"equity_history":__import__("copy").deepcopy(self.equity_history)} if self.equity_history is not None else {})}

    @classmethod
    def from_dict(cls, raw: dict) -> FirmRegistry:
        if (type(raw) is not dict or set(raw) not in ({"schema_version","active_ids","records"},{"schema_version","active_ids","records","equity_history"}) or
                type(raw["schema_version"]) is not int or raw["schema_version"]!=1 or
                type(raw["active_ids"]) is not list or type(raw["records"]) is not list):
            raise ValueError("invalid legal firm registry schema")
        records=[]
        for item in raw["records"]:
            base=set(FirmIdentity.__dataclass_fields__)-{"subscription_cents"}
            if type(item) is not dict or set(item) not in (base,base|{"subscription_cents","ownership_shares"}) or type(item["owners"]) is not list:
                raise ValueError("invalid firm identity schema")
            values={**item,"owners":tuple(item["owners"])}
            shares=values.pop("ownership_shares",None)
            if "subscription_cents" in values:
                if type(values["subscription_cents"]) is not list:
                    raise ValueError("invalid equity subscription schema")
                values["subscription_cents"]=tuple(values["subscription_cents"])
            record=FirmIdentity(**values)
            if shares is not None and shares!=[list(row) for row in record.ownership_shares]:
                raise ValueError("ownership shares do not sum exactly to one")
            records.append(record)
        return cls(records,list(raw["active_ids"]),raw.get("equity_history"))
