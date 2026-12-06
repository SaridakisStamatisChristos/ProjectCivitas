"""Production use of adopted techniques; all monetary/physical stocks remain real."""
from civitas.numeric import I64_MAX
from civitas.production_network import Recipe,Input
from civitas.research_projects import reservations
from civitas.adoption import training_workers
import math
import numpy as np

def enabled(c):
    return c.technology is not None and "deployment" in c.technology

def validate_config(raw,c,ids):
    if type(raw) is not dict or set(raw)!={"version","sector_entry"} or type(raw["version"]) is not int or raw["version"]!=1 or type(raw["sector_entry"]) is not dict or "adoption" not in c.technology:
        raise ValueError("invalid deployment contract")
    for sector,name in raw["sector_entry"].items():
        if type(name) is not str or name not in ids or ids[name]["sector"]!=sector:raise ValueError("invalid predeclared sector entry technique")
    if c.production_network is not None and "environment" in c.production_network:
        from civitas.environment import EnvironmentalContract
        env=EnvironmentalContract.from_scenario(c)
        sectors={s.name:i for i,s in enumerate(c.sectors)}
        for t in ids.values():
            k=sectors[t["sector"]]
            if any(x.quantity(t["capacity_units"])>I64_MAX for x in (*env.resource_inputs[k],*env.emission_outputs[k])):
                raise ValueError("technology exceeds environmental coefficient storage")

def identity_technique(s,c,firm_id,at_step):
    """Use completed adoption history even for legal entities closed later."""
    if not enabled(c) or firm_id is None:return None
    from civitas.technology import registry
    chosen=None
    for i,r in sorted(s.technology.adoption.items(),key=lambda x:(x[1]["complete_at"],x[0])):
        if r["firm_id"]==firm_id and r["status"]=="adopted" and r["complete_at"]<=at_step:chosen=r["technique"]
    return registry(c)[chosen] if chosen is not None else None

def slot_technique(s,c,f):
    if not enabled(c):return None
    return identity_technique(s,c,s.firm_registry.active_ids[f],s.step)

def entry_allowed(c,f,t):
    if not enabled(c):return True
    required=c.technology["deployment"]["sector_entry"].get(c.sectors[f//c.firms_per_sector].name)
    if required is None:return True
    if t is None:return False
    from civitas.technology import key,registry
    ids=registry(c);todo=[key(t)];seen=set()
    while todo:
        item=todo.pop()
        if item==required:return True
        if item not in seen:seen.add(item);todo.extend(ids[item]["prerequisites"])
    return False

def recipe(c,network,f,t):
    sec=f//c.firms_per_sector;original=network.recipes[sec]
    if not entry_allowed(c,f,t):return Recipe(original.output,0,())
    if t is None:return original
    return Recipe(original.output,t["capacity_units"],tuple(Input(**x) for x in sorted(t["inputs"],key=lambda x:x["commodity"])))

def resource_intensity(c,f,t):
    return c.sectors[f//c.firms_per_sector].resource_per_unit if t is None else t["resource_per_unit"]

def labor_multiplier(c,f,t,automation):
    base=c.sectors[f//c.firms_per_sector].productivity*(1+automation)
    return base if t is None else base*t["productivity_bps"]/10000

def forecast(s,c,network,households):
    """Bounded per-firm backward planning; forecast is not physical supply."""
    nf=c.firms_per_sector;ns=len(c.sectors)
    recipes=[recipe(c,network,f,slot_technique(s,c,f)) for f in range(nf*ns)]
    capacities=[sum(r.capacity_units for r in recipes[k*nf:(k+1)*nf] if r.capacity_units>0) for k in range(ns)]
    base=[math.ceil(households*q.demand_probability) for q in c.sectors]
    targets=[min(v,cap) for v,cap in zip(base,capacities)]
    extra=[0]*ns
    for _ in range(ns):
        extra=[0]*ns
        for k,target in enumerate(targets):
            group=recipes[k*nf:(k+1)*nf]
            # Deterministic bounded assignment; only approximate demand planning.
            remaining=target
            for r in group:
                amount=min(remaining,r.capacity_units);remaining-=amount
                for inp in r.inputs:extra[network.catalog.sector_outputs.index(inp.commodity)]+=inp.required(amount)
        targets=[min(b+d,cap) for b,d,cap in zip(base,extra,capacities)]
    return [min(d,cap) for d,cap in zip(extra,capacities)]

def audit_output(s,c,production,automation):
    """Independent capacity/labor constraints from actual employed people."""
    if not enabled(c):return
    reserved_workers,reserved_capital=reservations(s,s.step);reserved_workers|=training_workers(s,s.step)
    for f,value in enumerate(production):
        n=int(value);t=slot_technique(s,c,f);sec=f//c.firms_per_sector
        workers=[int(p) for p in np.flatnonzero(s.last_employment==f)]
        if any(p in reserved_workers or not s.participation[p] for p in workers):raise AssertionError("double allocated or ineligible production labor")
        if not entry_allowed(c,f,t) and (workers or n):raise AssertionError("production before sector entry")
        if t is not None:
            if any(s.skills[p,sec]*10000<t["skill_floor_bps"] for p in workers):raise AssertionError("unqualified technology labor")
            if n>t["capacity_units"]:raise AssertionError("technique capacity exceeded")
        if c.capital_enabled:
            cap=int(s.firm_capital[f])-reserved_capital.get(f,0)
            if n>max(0,cap)*c.capital_output_per_unit or (t is not None and cap<t["capital_min_units"] and (workers or n)):raise AssertionError("technology capital service constraint")
        # Use the actual skill vector; integer output may not exceed its modeled labor potential.
        limit=math.floor(float(s.skills[workers,sec].sum())*labor_multiplier(c,f,t,automation))
        if n>limit:raise AssertionError("output exceeds employed labor potential")
