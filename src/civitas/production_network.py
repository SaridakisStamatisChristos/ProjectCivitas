"""Fixed-proportion production and actual opening-stock procurement.

All coefficients describe input storage quanta per output storage quantum.
A production batch rounds required inputs UP, not down. Every procurement
precedes manufacture; goods made this period cannot feed this period.
"""
from __future__ import annotations
from dataclasses import dataclass
from typing import TYPE_CHECKING
import numpy as np
from civitas.commodities import CommodityCatalog
from civitas.numeric import I64_MAX, checked_i64, add_at
from civitas.economy_costs import allocated_basis
from civitas.logistics import LogisticsConfig
from civitas.environment import EnvironmentalContract
if TYPE_CHECKING:
    from civitas.state import State
    from civitas.model import Scenario

@dataclass(frozen=True)
class Input:
    commodity: str
    numerator: int
    denominator: int
    def required(self, output: int)->int:
        return (output*self.numerator+self.denominator-1)//self.denominator

@dataclass(frozen=True)
class Recipe:
    output: str
    capacity_units: int
    inputs: tuple[Input,...]

@dataclass(frozen=True)
class ProductionNetwork:
    catalog: CommodityCatalog
    recipes: tuple[Recipe,...]
    logistics: LogisticsConfig | None = None
    environment: EnvironmentalContract | None = None

    @classmethod
    def from_scenario(cls, c:Scenario):
        if c.commodity_catalog is None:
            raise ValueError("production network requires commodity catalog")
        catalog=CommodityCatalog.from_dict(c.commodity_catalog)
        raw=c.production_network
        if (type(raw) is not dict or not {"schema_version","recipes"}<=set(raw) or not set(raw)<={"schema_version","recipes","logistics","environment"} or
                type(raw["schema_version"]) is not int or raw["schema_version"]!=1 or
                type(raw["recipes"]) is not list):
            raise ValueError("invalid production network schema")
        if not c.cost_basis_accounting_enabled:
            raise ValueError("production network requires historical-cost accounting")
        recipes={}
        for r in raw["recipes"]:
            if type(r) is not dict or set(r)!={"output","capacity_units","inputs"}:
                raise ValueError("invalid recipe schema")
            output=r["output"]
            if type(output) is not str or output not in catalog.sector_outputs or output in recipes:
                raise ValueError("unknown or duplicate recipe output")
            capacity=r["capacity_units"]
            if type(capacity) is not int or not 1<=capacity<=I64_MAX:
                raise ValueError("invalid recipe capacity")
            if type(r["inputs"]) is not list or len(r["inputs"])>len(c.sectors):
                raise ValueError("invalid recipe input list")
            seen=set(); inputs=[]
            for x in r["inputs"]:
                if type(x) is not dict or set(x)!={"commodity","numerator","denominator"}:
                    raise ValueError("invalid recipe input coefficient")
                cid=x["commodity"]
                if (type(cid) is not str or cid not in catalog.sector_outputs or cid in seen or
                        catalog.commodity(cid).kind not in {"intermediate","dual_use"}):
                    raise ValueError("invalid or duplicate intermediate commodity")
                n,d=x["numerator"],x["denominator"]
                if any(type(v) is not int or not 1<=v<=I64_MAX for v in (n,d)):
                    raise ValueError("recipe coefficient must be positive rational")
                inp=Input(cid,n,d)
                if inp.required(capacity)>I64_MAX:
                    raise ValueError("maximum recipe input exceeds storage")
                seen.add(cid); inputs.append(inp)
            recipes[output]=Recipe(output,capacity,tuple(sorted(inputs,key=lambda x:x.commodity)))
        if set(recipes)!=set(catalog.sector_outputs):
            raise ValueError("exactly one recipe per sector output required")
        for cid,sec in zip(catalog.sector_outputs,c.sectors,strict=True):
            if catalog.commodity(cid).kind=="intermediate" and sec.demand_probability:
                raise ValueError("intermediate-only goods cannot have household demand")
        logistics=LogisticsConfig.from_dict(raw["logistics"]) if "logistics" in raw else None
        if logistics and len(c.sectors)**2*c.firms_per_sector>1_000_000:
            raise ValueError("buffered logistics exceeds supported dense input location count")
        environment=EnvironmentalContract.from_scenario(c) if 'environment' in raw else None
        return cls(catalog,tuple(recipes[x] for x in catalog.sector_outputs),logistics,environment)

    def forecasts(self,c:Scenario,households:int,state=None,base_units=None)->list[int]:
        """Bounded planning forecast, not guaranteed sales or demand creation.

        Start with exogenous household requests. Back-propagate anticipated
        downstream orders for at most number-of-sectors rounds, clamped to
        each sector's total physical capacity (also for cycles).
        """
        if state is not None:
            from civitas.deployment import enabled,forecast
            if enabled(c):return forecast(state,c,self,households)
        nf=c.firms_per_sector
        base=[int(np.ceil(households*s.demand_probability)) for s in c.sectors] if base_units is None else [int(x) for x in base_units]
        targets=[min(v,r.capacity_units*nf) for v,r in zip(base,self.recipes)]
        extra=[0]*len(base)
        for _ in self.recipes:
            extra=[0]*len(base)
            for target,recipe in zip(targets,self.recipes):
                # Estimate aggregate input with conservative per-firm rounding.
                q,rem=divmod(target,nf)
                for inp in recipe.inputs:
                    k=self.catalog.sector_outputs.index(inp.commodity)
                    extra[k]+=(nf-rem)*inp.required(q)+rem*inp.required(q+1)
            targets=[min(b+d,r.capacity_units*nf) for b,d,r in zip(base,extra,self.recipes)]
        return [min(d,r.capacity_units*nf) for d,r in zip(extra,self.recipes)]

@dataclass
class Procurement:
    purchases: np.ndarray
    revenues: np.ndarray
    cogs: np.ndarray
    sold: np.ndarray
    used: np.ndarray
    input_cost: np.ndarray
    losses: np.ndarray
    @classmethod
    def empty(cls,nf,ns):
        return cls(*(np.zeros(nf,dtype=np.int64) for _ in range(4)),np.zeros(ns,dtype=np.int64),np.zeros(nf,dtype=np.int64),np.zeros(nf,dtype=np.int64))

def _plan(state:State,c:Scenario,network:ProductionNetwork,buyer:int,output:int):
    """Pure purchase feasibility and cheapest-first allocations at current stock."""
    from civitas.deployment import slot_technique,recipe as select_recipe,resource_intensity
    from civitas.macro_closure import input_quota,rank_sellers,unit_fee
    tech=slot_technique(state,c,buyer);recipe=select_recipe(c,network,buyer,tech)
    from civitas.foreign import import_cost
    imports=output*resource_intensity(c,buyer,tech)*import_cost(c,state.step)
    budget=int(state.firm_cash[buyer])-output*resource_intensity(c,buyer,tech)*unit_fee(c,state.step)-imports
    if budget<0:return None
    plan=[]
    bridge=state.deposit_bridge
    reserves=bridge.network.reserve_balances() if bridge is not None and bridge.network is not None else None
    if reserves is not None:
        source_bank=bridge.deposit_adapter(bridge._checked_deposit(state,'firm',buyer)).bank
        treasury_bank=bridge.deposit_adapter(bridge._checked_deposit(state,'government',0)).bank
        fee=output*resource_intensity(c,buyer,tech)*unit_fee(c,state.step)
        if source_bank!=treasury_bank:
            if reserves[source_bank]<fee or reserves[treasury_bank]>I64_MAX-fee:return None
            reserves[source_bank]-=fee;reserves[treasury_bank]+=fee
        if imports:
            foreign_bank=bridge.deposit_adapter(bridge._checked_deposit(state,'foreign',0)).bank
            if source_bank!=foreign_bank:
                if reserves[source_bank]<imports or reserves[foreign_bank]>I64_MAX-imports:return None
                reserves[source_bank]-=imports;reserves[foreign_bank]+=imports
    for inp in recipe.inputs:
        sector=network.catalog.sector_outputs.index(inp.commodity)
        remaining=inp.required(output)
        suppliers=sorted(range(sector*c.firms_per_sector,(sector+1)*c.firms_per_sector),
                         key=lambda f:(int(state.prices[f]),f))
        suppliers=rank_sellers(c,state,suppliers) or suppliers
        quota=input_quota(c,state,suppliers,buyer,remaining)
        for seller in suppliers if quota is None else [f for f in suppliers if f in quota]+suppliers:
            from civitas.societies import firm_trade
            if not firm_trade(c,seller,buyer,state.step):continue
            if seller==buyer or not state.firm_active[seller] or not remaining:continue
            price=int(state.prices[seller])
            taken=sum(q[2] for q in plan if q[1]==seller) if quota is not None else 0
            units=min(remaining,int(state.inventory[seller])-taken,budget//price,
                      (I64_MAX-int(state.firm_cash[seller]))//price)
            if quota is not None:units=min(units,quota.pop(seller,I64_MAX))
            if reserves is not None:
                destination_bank=bridge.deposit_adapter(bridge._checked_deposit(state,'firm',seller)).bank
                if source_bank!=destination_bank:
                    units=min(units,reserves[source_bank]//price,(I64_MAX-reserves[destination_bank])//price)
                    reserves[source_bank]-=units*price;reserves[destination_bank]+=units*price
            if units:
                plan.append((sector,seller,units,units*price))
                budget-=units*price;remaining-=units
        if remaining:return None
    return plan

def procure(state:State,c:Scenario,network:ProductionNetwork,production:np.ndarray,flows:Procurement,unfilled:list|None=None)->None:
    """Reduce planned batches to feasible output and acquire/consume exact inputs.

    Internal transition: enclosing Simulation.step rolls back any failure.
    All purchases are from opening finished stock; no manufacturing occurs
    here. Seller's carrying cost is expensed, cash acquisition cost becomes
    part of the buyer's manufactured output. No intermediary stock persists
    in this just-in-time mode (C3 adds buffered logistics).
    """
    from civitas.macro_closure import get as closure_rule,input_shares
    shares=input_shares(c,state,network,production) if closure_rule(c,'fair_input_rationing') else None
    for offset in range(len(production)):
        buyer=(state.step+offset)%len(production)
        if not int(production[buyer]):continue
        lo,hi=0,int(production[buyer]) if shares is None else shares[buyer]
        while lo<hi:
            mid=(lo+hi+1)//2
            if _plan(state,c,network,buyer,mid) is not None:lo=mid
            else:hi=mid-1
        if unfilled is not None and lo<int(production[buyer]):
            from civitas.macro_closure import input_order
            unfilled.extend(input_order(state,c,network.recipes[buyer//c.firms_per_sector],
                                        network.catalog.sector_outputs.index,buyer,int(production[buyer]),lo))
        production[buyer]=lo
        plan=_plan(state,c,network,buyer,lo)
        if plan is None:raise AssertionError("zero batch not feasible")
        for sec,seller,units,cents in plan:
            basis=allocated_basis(stock_units=int(state.inventory[seller]),
                stock_cost_cents=int(state.firm_inventory_basis_cents[seller]),withdrawn_units=units)
            state.transfer("firm",buyer,"firm",seller,cents,"intermediate_purchase")
            state.inventory[seller]-=units
            state.firm_inventory_basis_cents[seller]-=basis
            add_at(flows.purchases,buyer,cents)
            add_at(flows.input_cost,buyer,cents)
            add_at(flows.revenues,seller,cents)
            add_at(flows.cogs,seller,basis)
            add_at(flows.sold,seller,units)
            add_at(flows.used,sec,units)
            add_at(state.network_inputs_used,sec,units)
            if state.trace_enabled:
                state.physical_events.append(dict(kind="intermediate_use",supplier=seller,buyer=buyer,
                    commodity=network.catalog.sector_outputs[sec],units=units,
                    seller_basis_cents=basis,cash_cents=cents))
