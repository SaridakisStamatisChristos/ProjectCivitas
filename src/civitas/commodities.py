"""Versioned physical quantities. A quantum is the smallest storable unit.

Units never identify commodities: two grades of steel may share kilograms
but are not fungible. Conversion is allowed only within the same commodity
and physical dimension. Recipes, not unit conversions, transform goods.
"""
from __future__ import annotations
from dataclasses import dataclass
from fractions import Fraction
from typing import TYPE_CHECKING
import re
from civitas.numeric import I64_MAX, checked_i64, exact_sum
if TYPE_CHECKING:
    from civitas.state import State

_ID = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{0,63}")
_DIMENSIONS = {"count", "mass", "volume", "energy", "time"}
_KINDS = {"intermediate", "final", "dual_use", "resource", "capital", "emission"}

def _id(value):
    if type(value) is not str or not _ID.fullmatch(value):
        raise ValueError(f"invalid physical identifier: {value!r}")
    return value

def _positive(value):
    if type(value) is not int or not 1 <= value <= I64_MAX:
        raise ValueError("positive signed-int64 integer required")
    return value

def _fields(raw, names):
    if type(raw) is not dict or set(raw)!=set(names):
        raise ValueError("invalid physical contract fields")

@dataclass(frozen=True)
class Unit:
    id: str
    dimension: str
    numerator: int = 1
    denominator: int = 1
    def __post_init__(self):
        _id(self.id)
        if type(self.dimension) is not str or self.dimension not in _DIMENSIONS:
            raise ValueError("unknown physical dimension")
        _positive(self.numerator); _positive(self.denominator)
    @property
    def scale(self):
        return Fraction(self.numerator,self.denominator)

@dataclass(frozen=True)
class Commodity:
    id: str
    unit: str
    kind: str
    grade: str
    def __post_init__(self):
        for v in (self.id,self.unit,self.grade): _id(v)
        if type(self.kind) is not str or self.kind not in _KINDS:
            raise ValueError("unknown commodity kind")

@dataclass(frozen=True)
class Quantity:
    commodity: str
    unit: str
    quanta: int
    def __post_init__(self):
        _id(self.commodity); _id(self.unit)
        checked_i64(self.quanta,label="physical quantity",nonnegative=True)

@dataclass(frozen=True)
class StockLocation:
    owner_kind: str
    owner_id: int
    compartment: str
    def __post_init__(self):
        if self.owner_kind not in {"firm_slot","environment","household","carrier"}:
            raise ValueError("unknown stock owner kind")
        if type(self.owner_id) is not int or self.owner_id<0:
            raise ValueError("invalid stock owner ID")
        if self.compartment not in {"finished","input","productive_capital","natural","transit","waste"}:
            raise ValueError("unknown stock compartment")

@dataclass(frozen=True)
class CommodityCatalog:
    units: tuple[Unit,...]
    commodities: tuple[Commodity,...]
    sector_outputs: tuple[str,...]
    resource: str
    capital: str
    def __post_init__(self):
        if not self.units or not self.commodities or len(self.units)>256 or len(self.commodities)>256:
            raise ValueError("catalog size outside supported domain")
        u={x.id:x for x in self.units}
        c={x.id:x for x in self.commodities}
        if len(u)!=len(self.units) or len(c)!=len(self.commodities):
            raise ValueError("duplicate physical ID")
        if any(x.unit not in u for x in self.commodities):
            raise ValueError("unknown commodity base unit")
        if not self.sector_outputs or len(set(self.sector_outputs))!=len(self.sector_outputs):
            raise ValueError("sector output IDs must be unique")
        if any(x not in c or c[x].kind not in {"intermediate","final","dual_use"} for x in self.sector_outputs):
            raise ValueError("invalid sector output commodity")
        if self.resource not in c or c[self.resource].kind!="resource":
            raise ValueError("invalid natural-resource commodity")
        if self.capital not in c or c[self.capital].kind!="capital":
            raise ValueError("invalid productive-capital commodity")
    @classmethod
    def from_dict(cls,raw):
        _fields(raw,("schema_version","units","commodities","sector_outputs","resource","capital"))
        if type(raw["schema_version"]) is not int or raw["schema_version"]!=1:
            raise ValueError("unsupported physical catalog schema")
        if any(type(raw[k]) is not list for k in ("units","commodities","sector_outputs")):
            raise ValueError("catalog arrays required")
        units=[]; commodities=[]
        for x in raw["units"]:
            _fields(x,("id","dimension","numerator","denominator")); units.append(Unit(**x))
        for x in raw["commodities"]:
            _fields(x,("id","unit","kind","grade")); commodities.append(Commodity(**x))
        return cls(tuple(units),tuple(commodities),tuple(raw["sector_outputs"]),raw["resource"],raw["capital"])
    def commodity(self,id):
        for c in self.commodities:
            if c.id==id: return c
        raise ValueError(f"unknown commodity {id!r}")
    def unit(self,id):
        for u in self.units:
            if u.id==id: return u
        raise ValueError(f"unknown unit {id!r}")
    def convert(self,q:Quantity,target_unit:str)->Quantity:
        commodity=self.commodity(q.commodity)
        source,target,base=self.unit(q.unit),self.unit(target_unit),self.unit(commodity.unit)
        if not source.dimension==target.dimension==base.dimension:
            raise ValueError("incompatible physical dimension")
        value=q.quanta*source.scale/target.scale
        if value.denominator!=1:
            raise ValueError("conversion requires fractional storage quantum")
        return Quantity(q.commodity,target_unit,checked_i64(value.numerator,nonnegative=True))
    def add(self,a:Quantity,b:Quantity)->Quantity:
        if a.commodity!=b.commodity:
            raise ValueError("nonfungible commodities cannot be pooled")
        b=self.convert(b,a.unit)
        return Quantity(a.commodity,a.unit,checked_i64(a.quanta+b.quanta,nonnegative=True))
    def validate_scenario(self,scenario):
        if len(self.sector_outputs)!=len(scenario.sectors):
            raise ValueError("catalog sector mapping differs from scenario")
        # Existing capital conversion is a one-for-one physical transformation.
        if scenario.capital_enabled:
            k=next((i for i,s in enumerate(scenario.sectors) if s.name==scenario.capital_input_sector),None)
            if k is None: raise ValueError('unknown capital conversion input sector')
            source=self.unit(self.commodity(self.sector_outputs[k]).unit)
            target=self.unit(self.commodity(self.capital).unit)
            if source.dimension!=target.dimension or source.scale!=target.scale:
                raise ValueError("legacy one-for-one capital conversion requires equal physical quanta")
    def snapshot(self,state:State,firms_per_sector:int)->dict:
        """Explicit stocks by commodity, owner and compartment; no mixed-unit sum."""
        rows=[]
        for slot in range(len(state.firm_cash)):
            cid=self.sector_outputs[slot//firms_per_sector]
            legal=(state.firm_registry.active_ids[slot] if state.firm_registry is not None else None)
            for commodity,compartment,amount in ((cid,"finished",int(state.inventory[slot])),
                    (self.capital,"productive_capital",int(state.firm_capital[slot]))):
                rows.append(dict(commodity=commodity,unit=self.commodity(commodity).unit,
                    owner_kind="firm_slot",owner_id=slot,legal_firm_id=legal,
                    compartment=compartment,quanta=amount))
        if state.public_assets is not None:
            rows.append(dict(commodity=self.capital,unit=self.commodity(self.capital).unit,
                owner_kind="government",owner_id=0,legal_firm_id=None,compartment="productive_capital",quanta=state.public_assets['capital_units']))
        rows.append(dict(commodity=self.resource,unit=self.commodity(self.resource).unit,
                    owner_kind="environment",owner_id=0,legal_firm_id=None,
                    compartment="natural",quanta=int(state.resource)))
        if state.environment is not None:
            for i,(cid,amount) in enumerate(sorted(state.environment.stocks.items()),start=1):
                rows.append(dict(commodity=cid,unit=self.commodity(cid).unit,owner_kind='environment',owner_id=i,
                                 legal_firm_id=None,compartment='natural' if self.commodity(cid).kind=='resource' else 'waste',quanta=amount))
        if state.logistics is not None:
            for slot,row in enumerate(state.logistics.stock):
                for k,amount in enumerate(row):
                    cid=self.sector_outputs[k]
                    rows.append(dict(commodity=cid,unit=self.commodity(cid).unit,owner_kind="firm_slot",
                        owner_id=slot,legal_firm_id=state.firm_registry.active_ids[slot] if state.firm_registry else None,
                        compartment="input",quanta=amount))
            for x in state.logistics.shipments:
                cid=self.sector_outputs[x["commodity"]]
                rows.append(dict(commodity=cid,unit=self.commodity(cid).unit,owner_kind="firm_slot",
                    owner_id=x["buyer"],legal_firm_id=x["buyer_legal_id"],compartment="transit",
                    shipment_id=x["shipment_id"],quanta=x["units"]))
        totals={c.id:0 for c in self.commodities}
        for row in rows:
            totals[row["commodity"]]+=row["quanta"]
        return {"stocks":rows,"totals":totals}
