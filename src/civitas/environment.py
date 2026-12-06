"""Additional typed resource reservoirs and emission stocks (opt-in).

The historical primary resource remains separate. These reservoirs are
unvalued physical quantities, not monetary assets or purchasable goods.
"""
from __future__ import annotations
from dataclasses import dataclass
from copy import deepcopy
from civitas.numeric import I64_MAX, checked_i64
from civitas.commodities import CommodityCatalog

@dataclass(frozen=True)
class Reservoir:
    commodity: str
    capacity: int
    initial: int
    flow_limit: int
    renewal: str
    rate_bps: int

@dataclass(frozen=True)
class Coefficient:
    commodity: str
    numerator: int
    denominator: int
    def quantity(self,n):
        return (n*self.numerator+self.denominator-1)//self.denominator

@dataclass(frozen=True)
class EnvironmentalContract:
    resources: tuple[Reservoir,...]
    emissions: tuple[Reservoir,...]
    resource_inputs: tuple[tuple[Coefficient,...],...]
    emission_outputs: tuple[tuple[Coefficient,...],...]

    @classmethod
    def from_scenario(cls,c):
        catalog=CommodityCatalog.from_dict(c.commodity_catalog)
        raw=c.production_network["environment"]
        if (type(raw) is not dict or set(raw)!={"schema_version","resources","emissions","requirements"}
                or type(raw["schema_version"]) is not int or raw["schema_version"]!=1):
            raise ValueError("invalid environment contract")
        seen=set()
        def stocks(kind):
            key="resources" if kind=="resource" else "emissions"
            if type(raw[key]) is not list or len(raw[key])>64:
                raise ValueError("invalid reservoir count")
            result=[]
            for x in raw[key]:
                if type(x) is not dict or set(x)!=set(Reservoir.__dataclass_fields__):
                    raise ValueError("invalid reservoir fields")
                r=Reservoir(**x)
                if (type(r.commodity) is not str or r.commodity in seen or r.commodity==catalog.resource
                    or catalog.commodity(r.commodity).kind!=kind):
                    raise ValueError("duplicate or wrongly typed environmental commodity")
                if any(type(v) is not int or not 0<=v<=I64_MAX for v in (r.capacity,r.initial,r.flow_limit,r.rate_bps)):
                    raise ValueError("invalid environmental stock or flow bounds")
                allowed={"none","logistic","linear"} if kind=="resource" else {"none","fractional_sink"}
                if (r.initial>r.capacity or r.rate_bps>10000 or type(r.renewal) is not str or
                        r.renewal not in allowed or (r.renewal=="none" and r.rate_bps)):
                    raise ValueError("invalid environmental renewal or sink rule")
                seen.add(r.commodity);result.append(r)
            return tuple(sorted(result,key=lambda r:r.commodity))
        resources=stocks("resource");emissions=stocks("emission")
        if not resources and not emissions:raise ValueError("empty environmental contract")
        if type(raw["requirements"]) is not list:raise ValueError("invalid resource recipe list")
        requirements={}
        capacities={r["output"]:r["capacity_units"] for r in c.production_network["recipes"]}
        def coefficients(rows,allowed,capacity):
            if type(rows) is not list or len(rows)>len(allowed):raise ValueError("invalid environmental coefficients")
            result=[];used=set()
            for item in rows:
                if type(item) is not dict or set(item)!=set(Coefficient.__dataclass_fields__):
                    raise ValueError("invalid environmental coefficient")
                z=Coefficient(**item)
                if (type(z.commodity) is not str or z.commodity not in allowed or z.commodity in used or
                    any(type(v) is not int or not 1<=v<=I64_MAX for v in (z.numerator,z.denominator)) or z.quantity(capacity)>I64_MAX):
                    raise ValueError("invalid resource/emission conversion coefficient")
                used.add(z.commodity);result.append(z)
            return tuple(sorted(result,key=lambda z:z.commodity))
        for row in raw["requirements"]:
            if (type(row) is not dict or set(row)!={"output","inputs","emissions"} or
                    type(row["output"]) is not str or row["output"] not in capacities or row["output"] in requirements):
                raise ValueError("invalid or duplicate environmental recipe")
            requirements[row["output"]]=(coefficients(row["inputs"],{r.commodity for r in resources},capacities[row["output"]]),
                coefficients(row["emissions"],{r.commodity for r in emissions},capacities[row["output"]]))
        if set(requirements)!=set(catalog.sector_outputs):
            raise ValueError("environment requires explicit input/emission rule per output")
        return cls(resources,emissions,tuple(requirements[x][0] for x in catalog.sector_outputs),
                   tuple(requirements[x][1] for x in catalog.sector_outputs))

@dataclass
class EnvironmentalState:
    stocks: dict[str,int]
    extracted: dict[str,int]
    regenerated: dict[str,int]
    emitted: dict[str,int]
    sunk: dict[str,int]
    @classmethod
    def initial(cls,contract):
        return cls({r.commodity:r.initial for r in contract.resources+contract.emissions},
            {r.commodity:0 for r in contract.resources},{r.commodity:0 for r in contract.resources},
            {r.commodity:0 for r in contract.emissions},{r.commodity:0 for r in contract.emissions})
    def to_dict(self):return deepcopy(vars(self))
    @classmethod
    def from_dict(cls,raw):
        if type(raw) is not dict or set(raw)!=set(cls.__dataclass_fields__):
            raise ValueError("invalid environment state schema")
        return cls(**deepcopy(raw))
    def discrepancies(self,contract):
        return {**{r.commodity:r.initial+self.regenerated[r.commodity]-self.extracted[r.commodity]-self.stocks[r.commodity] for r in contract.resources},
                **{r.commodity:r.initial+self.emitted[r.commodity]-self.sunk[r.commodity]-self.stocks[r.commodity] for r in contract.emissions}}
    def validate(self,contract):
        expected=EnvironmentalState.initial(contract)
        for key in vars(expected):
            values=getattr(self,key)
            if type(values) is not dict or set(values)!=set(getattr(expected,key)):raise ValueError("invalid environment stock keys")
            for n in values.values():checked_i64(n,nonnegative=True,label="environment quantity")
        for r in contract.resources+contract.emissions:
            if self.stocks[r.commodity]>r.capacity:raise ValueError("environment exceeds capacity")
        if any(self.discrepancies(contract).values()):raise ValueError("environment conservation violation")

def _flow(state,kind,cid,units,firm=None):
    if not units:return
    e=state.environment
    if kind=="environment_regenerate":store=e.regenerated;sign=1
    elif kind=="environment_extract":store=e.extracted;sign=-1
    elif kind=="environment_emit":store=e.emitted;sign=1
    elif kind=="environment_sink":store=e.sunk;sign=-1
    else:raise ValueError("unknown environmental flow")
    e.stocks[cid]=checked_i64(e.stocks[cid]+sign*units,nonnegative=True)
    store[cid]=checked_i64(store[cid]+units,nonnegative=True)
    if state.trace_enabled:
        event=dict(kind=kind,commodity=cid,units=units)
        if firm is not None:event["firm"]=firm
        state.physical_events.append(event)

def begin_environment(state,contract):
    for r in contract.resources:
        n=state.environment.stocks[r.commodity]
        if r.renewal=="logistic":
            gain=(n*(r.capacity-n)*r.rate_bps//(r.capacity*10000)) if r.capacity else 0
        elif r.renewal=="linear":gain=r.capacity*r.rate_bps//10000
        else:gain=0
        _flow(state,"environment_regenerate",r.commodity,min(gain,r.capacity-n))
    for r in contract.emissions:
        n=state.environment.stocks[r.commodity]
        _flow(state,"environment_sink",r.commodity,n*r.rate_bps//10000 if r.renewal=="fractional_sink" else 0)

def constrain_environment(state,c,contract,production):
    """Allocate additional resource and pollution headroom before procurement.

    Reserve in rotating firm order. Later input scarcity can reduce actual
    extraction; conservative unused reservations are not reallocated.
    """
    stocks=state.environment.stocks
    remaining={r.commodity:min(stocks[r.commodity],r.flow_limit) for r in contract.resources}
    remaining.update({r.commodity:min(r.capacity-stocks[r.commodity],r.flow_limit) for r in contract.emissions})
    for j in range(len(production)):
        f=(state.step+j)%len(production);sec=f//c.firms_per_sector
        coeffs=contract.resource_inputs[sec]+contract.emission_outputs[sec]
        n=int(production[f])
        for z in coeffs:n=min(n,remaining[z.commodity]*z.denominator//z.numerator)
        production[f]=n
        for z in coeffs:remaining[z.commodity]-=z.quantity(n)

def finalize_environment(state,c,contract,production):
    for f,n in enumerate(production):
        sec=f//c.firms_per_sector
        for z in contract.resource_inputs[sec]:_flow(state,"environment_extract",z.commodity,z.quantity(int(n)),f)
        for z in contract.emission_outputs[sec]:_flow(state,"environment_emit",z.commodity,z.quantity(int(n)),f)
    state.environment.validate(contract)
