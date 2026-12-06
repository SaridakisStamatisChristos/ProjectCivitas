"""Capacity-constrained household mobility over explicit market regions."""
from copy import deepcopy
import numpy as np
from civitas.demography import integer
from civitas.numeric import checked_i64

def validate_config(raw,c):
    if c.demography is None:raise ValueError("geography requires demography")
    if type(raw) is not dict or set(raw)-{"version","capacities","routes","initial_regions","cost_cents_per_person","resource_units_per_person","move_limit_people","moves"} or type(raw.get("version")) is not int or raw["version"]!=1:raise ValueError("invalid geography")
    caps=raw.get("capacities")
    if type(caps) is not list or len(caps)!=c.market_regions:raise ValueError("one capacity per region required")
    for x in caps:integer(x,0,1_000_000)
    if "initial_regions" in raw:
        v=raw["initial_regions"]
        if type(v) is not list or len(v)!=(c.population+c.household_size-1)//c.household_size:raise ValueError("initial region vector length")
        for r in v:integer(r,0,c.market_regions-1)
    routes=raw.get("routes")
    if routes is not None:
        if type(routes) is not list or len(routes)>1_000_000:raise ValueError("invalid routes")
        seen=set()
        for r in routes:
            if type(r) is not list or len(r)!=2 or r[0]==r[1]:raise ValueError("invalid directed route")
            for x in r:integer(x,0,c.market_regions-1)
            if tuple(r) in seen:raise ValueError("duplicate route")
            seen.add(tuple(r))
    for k in ("cost_cents_per_person","resource_units_per_person","move_limit_people"):integer(raw.get(k,1_000_000 if k=="move_limit_people" else 0))
    moves=raw.get("moves",[])
    if type(moves) is not list or len(moves)>1_000_000:raise ValueError("invalid movement schedule")
    seen=set()
    for e in moves:
        if type(e) is not dict or set(e)!={"step","household","destination"}:raise ValueError("invalid movement")
        key=(integer(e["step"],0,2**31-1),integer(e["household"],0,999999))
        integer(e["destination"],0,c.market_regions-1)
        if key in seen:raise ValueError("one move per household per period")
        seen.add(key)

def counts(s,c):
    live=s.demography.alive()
    members=s.household_of_agent[live]
    sizes=np.bincount(members,minlength=len(s.household_cash))
    pop=np.zeros(c.market_regions,dtype=np.int64)
    np.add.at(pop,np.asarray(s.demography.regions,dtype=np.int64),sizes)
    return sizes,pop

def validate_state(s,c):
    _,p=counts(s,c)
    if any(n>cap for n,cap in zip(p,c.geography["capacities"])):raise ValueError("regional population capacity exceeded")

def advance(s,c):
    from civitas.societies import allowed as exchange_allowed
    raw=c.geography;d=s.demography
    sizes,pop=counts(s,c);caps=raw["capacities"]
    routes=None if raw.get("routes") is None else set(map(tuple,raw["routes"]))
    limit=raw.get("move_limit_people",1_000_000)
    events=[]
    for e in sorted((x for x in raw.get("moves",[]) if x["step"]==s.step),key=lambda x:x["household"]):
        h=e["household"];k=e["destination"]
        row=dict(household=h,destination=k,cents=0,resource_units=0,people=0)
        if h>=len(d.regions) or not sizes[h]:
            events.append(dict(**row,status="ineligible",origin=None));continue
        origin=d.regions[h];n=int(sizes[h]);row.update(origin=origin,people=n)
        cost=n*raw.get("cost_cents_per_person",0);resource=n*raw.get("resource_units_per_person",0)
        if origin==k:status="same_region"
        elif routes is not None and (origin,k) not in routes:status="restricted"
        elif not exchange_allowed(c,"migration",origin,k,s.step):status="society_embargo"
        elif n>limit:status="quota"
        elif pop[k]+n>caps[k]:status="capacity"
        elif cost>int(s.household_cash[h]):status="unfunded"
        elif resource>s.resource:status="resource"
        else:
            status="moved"
            if cost:s.transfer("household",h,"government",0,cost,"migration_travel")
            s.resource-=resource
            s.cumulative_resource_extracted=checked_i64(s.cumulative_resource_extracted+resource,nonnegative=True)
            pop[origin]-=n;pop[k]+=n;limit-=n;d.regions[h]=k
            row.update(cents=cost,resource_units=resource)
        events.append(dict(**row,status=status))
    validate_state(s,c)
    return events

def audit(before,after,events,c):
    """Independent pure-list replay of legal access, occupancy and settled travel."""
    from civitas.societies import allowed as exchange_allowed
    raw=c.geography;regions=list(before.demography.regions);cash=list(map(int,before.household_cash));gov=before.gov_cash
    n=[0]*len(regions);population=[0]*c.market_regions
    for p,h in enumerate(before.household_of_agent):
        if before.demography.death_steps[p] is None:n[int(h)]+=1;population[regions[int(h)]]+=1
    limit=raw.get("move_limit_people",1_000_000);resource=before.resource;used=0;expected=[]
    for e in sorted((x for x in raw.get("moves",[]) if x["step"]==before.step),key=lambda x:x["household"]):
        h=e["household"];k=e["destination"]
        row=dict(household=h,destination=k,cents=0,resource_units=0,people=0)
        if h>=len(n) or not n[h]:expected.append(dict(**row,status="ineligible",origin=None));continue
        origin=regions[h];size=n[h];row.update(origin=origin,people=size)
        cost=size*raw.get("cost_cents_per_person",0);units=size*raw.get("resource_units_per_person",0)
        reasons=[(origin==k,"same_region"),(raw.get("routes") is not None and [origin,k] not in raw["routes"],"restricted"),(not exchange_allowed(c,"migration",origin,k,before.step),"society_embargo"),(size>limit,"quota"),(population[k]+size>raw["capacities"][k],"capacity"),(cost>cash[h],"unfunded"),(units>resource,"resource")]
        status=next((label for failed,label in reasons if failed),"moved")
        if status=="moved":
            cash[h]-=cost;gov+=cost;resource-=units;used+=units;limit-=size;population[origin]-=size;population[k]+=size;regions[h]=k
            row.update(cents=cost,resource_units=units)
        expected.append(dict(**row,status=status))
    if events!=expected or regions!=after.demography.regions or cash!=list(after.household_cash) or gov!=after.gov_cash or resource!=after.resource or before.cumulative_resource_extracted+used!=after.cumulative_resource_extracted or before.total_money()!=after.total_money():
        raise AssertionError("independent migration replay discrepancy")
    d=deepcopy(before.demography);d.regions=regions
    if d!=after.demography or not np.array_equal(before.household_of_agent,after.household_of_agent) or before.loans!=after.loans or before.bank!=after.bank or before.fiscal!=after.fiscal or any(not np.array_equal(a,b) for a,b in zip(before.firm_owner_households,after.firm_owner_households)):
        raise AssertionError("migration changed identities or contract titles")
    if any(x>cap for x,cap in zip(population,raw["capacities"])):raise AssertionError("regional capacity")
