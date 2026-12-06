"""Bounded input storage, paid dispatch, buyer-owned transit and physical loss.

Each location/commodity has its own capacity in that commodity's quanta.
A purchase transfers title at dispatch. Delivery changes location, not owner
or book cost. No new goods are manufactured by transport.
"""
from __future__ import annotations
from dataclasses import dataclass
from copy import deepcopy
from civitas.numeric import I64_MAX, checked_i64, add_at
from civitas.economy_costs import allocated_basis, checked_add_i64

@dataclass(frozen=True)
class LogisticsConfig:
    lead_periods: int
    storage_capacity: int
    transport_capacity: int
    buffer_batches: int
    spoilage_bps: int

    @classmethod
    def from_dict(cls,raw):
        if type(raw) is not dict or set(raw)!=set(cls.__dataclass_fields__):
            raise ValueError("invalid logistics fields")
        if any(type(x) is not int for x in raw.values()):
            raise ValueError("logistics values must be integers")
        obj=cls(**raw)
        if not (0<=obj.lead_periods<=1000 and 1<=obj.storage_capacity<=I64_MAX
                and 1<=obj.transport_capacity<=I64_MAX and 1<=obj.buffer_batches<=1000
                and 0<=obj.spoilage_bps<=10000):
            raise ValueError("invalid logistics capacity, timing or spoilage")
        return obj

@dataclass
class LogisticsState:
    stock: list[list[int]]
    basis: list[list[int]]
    shipments: list[dict]
    next_id: int
    wasted: list[int]

    @classmethod
    def empty(cls,nf,ns):
        return cls([[0]*ns for _ in range(nf)],[[0]*ns for _ in range(nf)],[],0,[0]*ns)

    def to_dict(self):
        return deepcopy(vars(self))

    @classmethod
    def from_dict(cls,raw):
        if type(raw) is not dict or set(raw)!=set(cls.__dataclass_fields__):
            raise ValueError("invalid logistics state fields")
        return cls(**deepcopy(raw))

    def pending(self,f,k):
        return sum(x["units"] for x in self.shipments if x["buyer"]==f and x["commodity"]==k)

    def owned_basis(self,f):
        return sum(self.basis[f])+sum(x["cash_cents"] for x in self.shipments if x["buyer"]==f)

    def totals(self):
        return [sum(row[k] for row in self.stock)+sum(x["units"] for x in self.shipments if x["commodity"]==k)
                for k in range(len(self.wasted))]

    def validate(self,state,c):
        cfg=LogisticsConfig.from_dict(c.production_network["logistics"])
        nf,ns=len(state.firm_cash),len(c.sectors)
        if (type(self.stock) is not list or type(self.basis) is not list or
                len(self.stock)!=nf or len(self.basis)!=nf or type(self.wasted) is not list or len(self.wasted)!=ns):
            raise ValueError("invalid input store dimensions")
        if type(self.next_id) is not int or not 0<=self.next_id<=I64_MAX:
            raise ValueError("invalid shipment identity counter")
        if type(self.shipments) is not list:
            raise ValueError("invalid pending shipments")
        seen=set()
        for x in self.shipments:
            fields={"shipment_id","supplier","buyer","commodity","units","cash_cents",
                    "arrival_step","buyer_legal_id","supplier_legal_id"}
            if type(x) is not dict or set(x)!=fields:
                raise ValueError("invalid shipment schema")
            if any(type(x[k]) is not int for k in fields-{"buyer_legal_id","supplier_legal_id"}):
                raise ValueError("noninteger shipment field")
            i,f,k=x["shipment_id"],x["buyer"],x["commodity"]
            if (not 0<=i<self.next_id or i in seen or not 0<=f<nf or not 0<=k<ns
                    or not 0<=x["supplier"]<nf or x["supplier"]==f or x["supplier"]//c.firms_per_sector!=k
                    or not state.firm_active[f] or not state.step<=x["arrival_step"]<=state.step+cfg.lead_periods
                    or not 0<x["units"]<=cfg.transport_capacity or not 0<x["cash_cents"]<=I64_MAX):
                raise ValueError("invalid pending shipment or duplicate title")
            if state.firm_registry is not None:
                if (type(x["buyer_legal_id"]) is not int or state.firm_registry.resolve(x["buyer_legal_id"])!=f
                        or type(x["supplier_legal_id"]) is not int or not 0<=x["supplier_legal_id"]<len(state.firm_registry.records)
                        or state.firm_registry.records[x["supplier_legal_id"]].slot!=x["supplier"]):
                    raise ValueError("shipment title references invalid legal entity")
            elif x["buyer_legal_id"] is not None or x["supplier_legal_id"] is not None:
                raise ValueError("unexpected legal shipment identity")
            seen.add(i)
        if [x["shipment_id"] for x in self.shipments]!=sorted(seen):
            raise ValueError("noncanonical pending shipment ordering")
        for f,(stocks,bases) in enumerate(zip(self.stock,self.basis,strict=True)):
            if type(stocks) is not list or type(bases) is not list or len(stocks)!=ns or len(bases)!=ns:
                raise ValueError("invalid input location shape")
            for k,(units,basis) in enumerate(zip(stocks,bases,strict=True)):
                if (type(units) is not int or type(basis) is not int or not 0<=units<=I64_MAX
                        or not 0<=basis<=I64_MAX or (not units and basis)
                        or units+self.pending(f,k)>cfg.storage_capacity):
                    raise ValueError("invalid input storage quantity or basis")
                if not state.firm_active[f] and (units or basis):
                    raise ValueError("closed firm retains input title")
            checked_i64(self.owned_basis(f),nonnegative=True,label="owned input basis")
        for v in self.wasted:checked_i64(v,nonnegative=True,label="cumulative input waste")

def _trace(state,kind,**event):
    if state.trace_enabled:state.physical_events.append(dict(kind=kind,**event))

def _deliver(state,x,kind):
    l=state.logistics;f,k=x["buyer"],x["commodity"]
    l.stock[f][k]=checked_add_i64(l.stock[f][k],x["units"])
    l.basis[f][k]=checked_add_i64(l.basis[f][k],x["cash_cents"])
    _trace(state,kind,**x)

def begin_period(state,cfg,flows):
    l=state.logistics
    pending=[]
    for x in l.shipments:
        if x["arrival_step"]==state.step:_deliver(state,x,"input_arrival")
        else:pending.append(x)
    l.shipments=pending
    for f,row in enumerate(l.stock):
        for k,units in enumerate(row):
            lost=units*cfg.spoilage_bps//10000
            if lost:
                basis=allocated_basis(stock_units=units,stock_cost_cents=l.basis[f][k],withdrawn_units=lost)
                l.stock[f][k]-=lost;l.basis[f][k]-=basis
                l.wasted[k]=checked_add_i64(l.wasted[k],lost)
                add_at(flows.losses,f,basis)
                _trace(state,"input_spoilage",buyer=f,commodity=k,units=lost,basis_cents=basis)

def procure_buffered(state,c,network,production,flows):
    """Acquire opening-stock inputs, then consume only delivered quantities."""
    l=state.logistics;cfg=network.logistics;nf=len(production)
    for offset in range(nf):
        f=(state.step+offset)%nf;target=int(production[f])
        if not target:continue
        from civitas.deployment import slot_technique,recipe as select_recipe,resource_intensity
        tech=slot_technique(state,c,f);recipe=select_recipe(c,network,f,tech)
        budget=max(0,int(state.firm_cash[f])-target*resource_intensity(c,f,tech)*c.resource_extraction_fee_cents_per_unit)
        for inp in recipe.inputs:
            k=network.catalog.sector_outputs.index(inp.commodity)
            owned=l.stock[f][k]+l.pending(f,k)
            want=min(cfg.transport_capacity,cfg.storage_capacity-owned,
                     max(0,inp.required(target)*cfg.buffer_batches-owned))
            suppliers=sorted(range(k*c.firms_per_sector,(k+1)*c.firms_per_sector),
                             key=lambda i:(int(state.prices[i]),i))
            for seller in suppliers:
                from civitas.societies import firm_trade
                if not firm_trade(c,seller,f,state.step):continue
                if seller==f or not state.firm_active[seller] or not want:continue
                quote=int(state.prices[seller])
                units=min(want,int(state.inventory[seller]),budget//quote,
                          (I64_MAX-int(state.firm_cash[seller]))//quote,
                          (I64_MAX-l.owned_basis(f))//quote)
                if not units:continue
                paid=units*quote
                basis=allocated_basis(stock_units=int(state.inventory[seller]),
                    stock_cost_cents=int(state.firm_inventory_basis_cents[seller]),withdrawn_units=units)
                x=dict(shipment_id=l.next_id,supplier=seller,buyer=f,commodity=k,units=units,cash_cents=paid,
                    arrival_step=checked_i64(state.step+cfg.lead_periods,nonnegative=True),
                    buyer_legal_id=state.firm_registry.active_id(f) if state.firm_registry else None,
                    supplier_legal_id=state.firm_registry.active_id(seller) if state.firm_registry else None)
                l.next_id=checked_i64(l.next_id+1,nonnegative=True)
                state.transfer("firm",f,"firm",seller,paid,"intermediate_purchase")
                state.inventory[seller]-=units;state.firm_inventory_basis_cents[seller]-=basis
                add_at(flows.purchases,f,paid);add_at(flows.revenues,seller,paid)
                add_at(flows.cogs,seller,basis);add_at(flows.sold,seller,units)
                _trace(state,"input_dispatch",**x,seller_basis_cents=basis)
                if cfg.lead_periods:l.shipments.append(x)
                else:_deliver(state,x,"input_delivery")
                budget-=paid;want-=units
        feasible=target
        for inp in recipe.inputs:
            k=network.catalog.sector_outputs.index(inp.commodity)
            feasible=min(feasible,l.stock[f][k]*inp.denominator//inp.numerator)
        production[f]=feasible
        for inp in recipe.inputs:
            k=network.catalog.sector_outputs.index(inp.commodity)
            units=inp.required(feasible)
            if not units:continue
            basis=allocated_basis(stock_units=l.stock[f][k],stock_cost_cents=l.basis[f][k],withdrawn_units=units)
            l.stock[f][k]-=units;l.basis[f][k]-=basis
            add_at(flows.input_cost,f,basis);add_at(flows.used,k,units)
            add_at(state.network_inputs_used,k,units)
            _trace(state,"input_consume",buyer=f,commodity=k,units=units,basis_cents=basis)

def dispose_firm(state,f):
    """Explicitly scrap all owned inputs and undelivered title on liquidation."""
    l=state.logistics
    loss=l.owned_basis(f)
    for k,units in enumerate(l.stock[f]):
        if units:
            _trace(state,"input_disposal",buyer=f,commodity=k,units=units,basis_cents=l.basis[f][k])
            l.wasted[k]=checked_add_i64(l.wasted[k],units)
            l.stock[f][k]=l.basis[f][k]=0
    pending=[]
    for x in l.shipments:
        if x["buyer"]==f:
            _trace(state,"shipment_disposal",**x)
            k=x["commodity"];l.wasted[k]=checked_add_i64(l.wasted[k],x["units"])
        else:pending.append(x)
    l.shipments=pending
    return loss
