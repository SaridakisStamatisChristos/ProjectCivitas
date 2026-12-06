"""Finite R&D attempts, distinct research labor/capital services, and knowledge rights."""
from collections import defaultdict
from copy import deepcopy
import hashlib
import numpy as np
from civitas.demography import integer
from civitas.numeric import I64_MAX, checked_i64, floor_stock_fraction

def validate_config(raw,c,ids):
    from civitas.technology import identifier
    if c.firm_identity_mode!="legal_entity_v1" or not c.capital_enabled:raise ValueError("research requires legal entities and physical capital")
    if type(raw) is not dict or set(raw)!={"ip","projects"} or raw["ip"] not in ("open","exclusive") or type(raw["projects"]) is not list or len(raw["projects"])>10000:
        raise ValueError("invalid research contract")
    seen=set()
    for p in raw["projects"]:
        if type(p) is not dict or set(p)!={"id","step","firm_id","technique","workers","wage_cents","capital_units","resource_units","success_bps"}:raise ValueError("invalid research project")
        i=identifier(p["id"])
        if i in seen:raise ValueError("duplicate research project")
        seen.add(i);integer(p["step"],0,2**31-1);integer(p["firm_id"])
        if type(p["technique"]) is not str or p["technique"] not in ids:raise ValueError("unknown research target")
        integer(p["workers"],1,1000000);integer(p["wage_cents"],1,I64_MAX)
        integer(p["capital_units"],1,I64_MAX);integer(p["resource_units"],1,c.resource_capacity)
        integer(p["success_bps"],0,10000)
        if p["workers"]*p["wage_cents"]>I64_MAX:raise ValueError("research payroll overflow")

def draw(c,p):
    return hashlib.sha256(f"civitas-research-v1:{c.seed}:{p['id']}:{p['step']}".encode("ascii")).hexdigest()

def success(c,p):
    return int(draw(c,p),16)*10000 < p["success_bps"]*(1<<256)

def available_workers(s,c,f,t,used):
    sec=f//c.firms_per_sector;region=(f%c.firms_per_sector)%c.market_regions
    if s.demography is not None:regions=s.demography.regions
    elif c.household_region_assignment=="balanced_shuffle" and c.market_regions>1:
        regions=np.arange(len(s.household_cash),dtype=np.int64)%c.market_regions
        np.random.default_rng(np.random.SeedSequence([c.seed,c.region_assignment_seed,20261113])).shuffle(regions)
    else:regions=np.arange(len(s.household_cash))%c.market_regions
    return [int(i) for i in np.flatnonzero(s.participation) if int(i) not in used and s.skills[i,sec]*10000>=t["skill_floor_bps"] and (not c.restrict_labor_hiring or regions[int(s.household_of_agent[i])]==region)]

def reservations(s,step):
    workers=set();capital=defaultdict(int)
    if s.technology is not None and s.technology.research is not None:
        for r in s.technology.research.values():
            if r["at_step"]==step and r["status"] in ("success","failure"):
                workers.update(r["workers"]);capital[r["slot"]]+=r["capital_units"]
    return workers,capital

def advance(s,c):
    from civitas.technology import registry
    raw=c.technology.get("research")
    if raw is None:return []
    ts=s.technology;ids=registry(c);opening={k for k,v in ts.available.items() if v<s.step};events=[]
    used=set();reserved=defaultdict(int)
    depreciation=floor_stock_fraction(s.firm_capital,c.capital_depreciation_rate)
    for p in sorted(raw["projects"],key=lambda x:x["id"]):
        if p["step"]!=s.step:continue
        name=p["technique"];t=ids[name];firm=p["firm_id"]
        slot=s.firm_registry.active_ids.index(firm) if firm in s.firm_registry.active_ids else None
        r=dict(at_step=s.step,technique=name,firm_id=firm,slot=slot,status=None,workers=[],payments=[],cents=0,capital_units=0,resource_units=0,draw=None,rights=None)
        if name in ts.available:r["status"]="already_known"
        elif not set(t["prerequisites"])<=opening:r["status"]="prerequisite"
        elif slot is None:r["status"]="inactive"
        elif c.sectors[slot//c.firms_per_sector].name!=t["sector"]:r["status"]="sector"
        elif int(s.firm_capital[slot])-int(depreciation[slot])-reserved[slot]<p["capital_units"]:r["status"]="capital"
        elif int(s.firm_cash[slot])<p["workers"]*p["wage_cents"]:r["status"]="unfunded"
        elif s.resource<p["resource_units"]:r["status"]="resource"
        else:
            workers=available_workers(s,c,slot,t,used)[:p["workers"]]
            if len(workers)!=p["workers"]:r["status"]="labor"
            else:
                payments=defaultdict(int)
                for w in workers:payments[int(s.household_of_agent[w])]+=p["wage_cents"]
                if any(int(s.household_cash[h])+n>I64_MAX for h,n in payments.items()) or s.cumulative_resource_extracted+p["resource_units"]>I64_MAX:r["status"]="capacity"
                else:
                    for h,n in sorted(payments.items()):s.transfer("firm",slot,"household",h,n,"research_wage")
                    s.resource-=p["resource_units"];s.cumulative_resource_extracted=checked_i64(s.cumulative_resource_extracted+p["resource_units"],nonnegative=True)
                    used.update(workers);reserved[slot]+=p["capital_units"]
                    won=success(c,p)
                    r.update(status="success" if won else "failure",workers=workers,payments=[dict(household=h,cents=n) for h,n in sorted(payments.items())],cents=p["workers"]*p["wage_cents"],capital_units=p["capital_units"],resource_units=p["resource_units"],draw=draw(c,p),rights=(firm if raw["ip"]=="exclusive" else "open") if won else None)
                    if won:ts.available[name]=s.step
        ts.research[p["id"]]=r
        events.append(dict(kind="research_attempt",project=p["id"],**deepcopy(r)))
    return events

def validate_record(c,p,r,known,s):
    from civitas.technology import registry
    fields={"at_step","technique","firm_id","slot","status","workers","payments","cents","capital_units","resource_units","draw","rights"}
    if type(r) is not dict or set(r)!=fields or r["at_step"]!=p["step"] or r["technique"]!=p["technique"] or r["firm_id"]!=p["firm_id"]:raise ValueError("invalid research record")
    slot=r["slot"]
    if slot is not None:integer(slot,0,len(s.firm_cash)-1)
    if r["status"] in ("success","failure"):
        if slot is None or p["technique"] in known or not set(registry(c)[p["technique"]]["prerequisites"])<=set(known):raise ValueError("unauthorized research")
        if p["firm_id"]>=len(s.firm_registry.records):raise ValueError("unknown research firm")
        legal=s.firm_registry.records[p["firm_id"]]
        if legal.slot!=slot or legal.opened_step>p["step"] or (legal.closed_step is not None and legal.closed_step<=p["step"]):raise ValueError("stale research firm")
        if c.sectors[slot//c.firms_per_sector].name!=registry(c)[p["technique"]]["sector"]:raise ValueError("research sector mismatch")
        if type(r["workers"]) is not list or len(r["workers"])!=p["workers"] or r["workers"]!=sorted(set(r["workers"])):raise ValueError("invalid research workers")
        for w in r["workers"]:integer(w,0,len(s.participation)-1)
        if type(r["payments"]) is not list:raise ValueError("invalid research payments")
        for x in r["payments"]:
            if type(x) is not dict or set(x)!={"household","cents"}:raise ValueError("invalid research payment")
            integer(x["household"],0,len(s.household_cash)-1);integer(x["cents"],1,I64_MAX)
        if sum(x["cents"] for x in r["payments"])!=p["workers"]*p["wage_cents"]:raise ValueError("research payroll mismatch")
        won=success(c,p)
        if r["status"]!=("success" if won else "failure") or r["draw"]!=draw(c,p) or r["rights"]!=((p["firm_id"] if c.technology["research"]["ip"]=="exclusive" else "open") if won else None) or r["cents"]!=p["workers"]*p["wage_cents"] or r["capital_units"]!=p["capital_units"] or r["resource_units"]!=p["resource_units"]:raise ValueError("research outcome mismatch")
    elif r["status"] not in {"already_known","prerequisite","inactive","sector","capital","unfunded","resource","labor","capacity"} or r["workers"]!=[] or r["payments"]!=[] or any(r[k]!=0 for k in ("cents","capital_units","resource_units")) or r["draw"] is not None or r["rights"] is not None:
        raise ValueError("invalid denied research attempt")

def audit(before,after,events,c):
    """Reconstruct finite settlement and reject labor/capital double allocation."""
    from civitas.technology import registry
    ids=registry(c);raw=c.technology["research"];known=dict(before.technology.available)
    opening={k for k,v in known.items() if v<before.step}
    cash=list(map(int,before.firm_cash));hh=list(map(int,before.household_cash));resource=int(before.resource);extracted=before.cumulative_resource_extracted
    workers=set();reserved=defaultdict(int);expected=[];history=deepcopy(before.technology.research)
    remaining=[int(v)-int(d) for v,d in zip(before.firm_capital,floor_stock_fraction(before.firm_capital,c.capital_depreciation_rate),strict=True)]
    for p in sorted(raw["projects"],key=lambda x:x["id"]):
        if p["step"]!=before.step:continue
        t=ids[p["technique"]];slot=next((i for i,v in enumerate(before.firm_registry.active_ids) if v==p["firm_id"]),None)
        r=dict(at_step=before.step,technique=p["technique"],firm_id=p["firm_id"],slot=slot,status=None,workers=[],payments=[],cents=0,capital_units=0,resource_units=0,draw=None,rights=None)
        amount=p["workers"]*p["wage_cents"]
        if p["technique"] in known:r["status"]="already_known"
        elif any(k not in opening for k in t["prerequisites"]):r["status"]="prerequisite"
        elif slot is None:r["status"]="inactive"
        elif c.sectors[slot//c.firms_per_sector].name!=t["sector"]:r["status"]="sector"
        elif remaining[slot]<p["capital_units"]:r["status"]="capital"
        elif cash[slot]<amount:r["status"]="unfunded"
        elif resource<p["resource_units"]:r["status"]="resource"
        else:
            eligible=available_workers(before,c,slot,t,workers)[:p["workers"]]
            if len(eligible)<p["workers"]:r["status"]="labor"
            else:
                amounts={}
                for w in eligible:
                    h=int(before.household_of_agent[w]);amounts[h]=amounts.get(h,0)+p["wage_cents"]
                if any(hh[h]+n>I64_MAX for h,n in amounts.items()) or extracted+p["resource_units"]>I64_MAX:r["status"]="capacity"
                else:
                    cash[slot]-=amount
                    for h,n in amounts.items():hh[h]+=n
                    resource-=p["resource_units"];extracted+=p["resource_units"];remaining[slot]-=p["capital_units"];workers.update(eligible)
                    won=success(c,p)
                    r.update(status="success" if won else "failure",workers=eligible,payments=[dict(household=h,cents=n) for h,n in sorted(amounts.items())],cents=amount,capital_units=p["capital_units"],resource_units=p["resource_units"],draw=draw(c,p),rights=(p["firm_id"] if raw["ip"]=="exclusive" else "open") if won else None)
                    if won:known[p["technique"]]=before.step
        expected.append(dict(kind="research_attempt",project=p["id"],**r));history[p["id"]]=r
    if events!=expected or after.technology.research!=history or after.technology.available!=known or list(after.firm_cash)!=cash or list(after.household_cash)!=hh or after.resource!=resource or after.cumulative_resource_extracted!=extracted or before.total_money()!=after.total_money() or not np.array_equal(before.firm_capital,after.firm_capital) or not np.array_equal(before.inventory,after.inventory):
        raise AssertionError("independent research settlement mismatch")

def rights(s,c,name):
    if s.technology.research is not None:
        for row in s.technology.research.values():
            if row["technique"]==name and row["status"]=="success":return row["rights"]
    return "open"
