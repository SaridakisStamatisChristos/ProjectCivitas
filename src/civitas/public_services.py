"""Period rental occupancy and finite, funded synthetic public service access."""
from civitas.demography import integer
from civitas.numeric import checked_i64
import numpy as np

def validate_config(raw,c):
    if c.geography is None:raise ValueError("public_services requires geography")
    if type(raw) is not dict or set(raw)-{"version","housing","services"} or type(raw.get("version")) is not int or raw["version"]!=1:raise ValueError("invalid public services")
    def vector(v):
        if type(v) is not list or len(v)!=c.market_regions:raise ValueError("one value per region required")
        for x in v:integer(x)
    h=raw.get("housing")
    if h is not None:
        if type(h) is not dict or set(h)!={"slots","rent_cents"}:raise ValueError("invalid housing")
        vector(h["slots"]);vector(h["rent_cents"])
    services=raw.get("services",[])
    if type(services) is not list or len(services)>100:raise ValueError("invalid services list")
    names=set()
    for s in services:
        if type(s) is not dict or set(s)!={"name","sector","capacity","cost_cents","resource_units","budget_cents"}:raise ValueError("invalid service")
        name=s["name"]
        if type(name) is not str or not name or len(name)>64 or not name.replace("_","").isalnum() or name in names:raise ValueError("invalid/duplicate service name")
        names.add(name)
        if s["sector"] not in {q.name for q in c.sectors}:raise ValueError("unknown service provider sector")
        vector(s["capacity"])
        for k in ("cost_cents","resource_units","budget_cents"):integer(s[k])

def advance(s,c):
    raw=c.public_services;events=[]
    housing=raw.get("housing")
    active=list(map(int,s.active_households()))
    regions=s.demography.regions
    if housing is not None:
        slots=list(housing["slots"])
        for h in active:
            r=regions[h];rent=housing["rent_cents"][r]
            status="occupied"
            if slots[r]==0:status="capacity"
            elif int(s.household_cash[h])<rent:status="unfunded"
            else:
                slots[r]-=1
                if rent:s.transfer("household",h,"government",0,rent,"housing_rent")
            events.append(dict(kind="housing",household=h,region=r,status=status,cents=rent if status=="occupied" else 0))
    for service in raw.get("services",[]):
        seats=list(service["capacity"]);budget=service["budget_cents"]
        sector=next(k for k,q in enumerate(c.sectors) if q.name==service["sector"])
        providers=[next((f for f in range(sector*c.firms_per_sector,(sector+1)*c.firms_per_sector) if f%c.firms_per_sector%c.market_regions==r and s.firm_active[f]),None) for r in range(c.market_regions)]
        for p in np.flatnonzero(s.demography.alive()):
            p=int(p);h=int(s.household_of_agent[p]);r=regions[h];provider=providers[r]
            price=service["cost_cents"];resource=service["resource_units"]
            status="delivered"
            if seats[r]==0:status="capacity"
            elif provider is None:status="no_provider"
            elif price>min(budget,s.gov_cash):status="unfunded"
            elif resource>s.resource:status="resource"
            else:
                seats[r]-=1;budget-=price
                if price:s.transfer("government",0,"firm",provider,price,"public_service")
                s.resource-=resource;s.cumulative_resource_extracted=checked_i64(s.cumulative_resource_extracted+resource,nonnegative=True)
            events.append(dict(kind="service",service=service["name"],person=p,household=h,region=r,status=status,provider=provider if status=="delivered" else None,cents=price if status=="delivered" else 0,resource_units=resource if status=="delivered" else 0))
    return events

def audit(before,after,events,c):
    """Independent occupancy, appropriation, supplier and resource replay."""
    raw=c.public_services;cash=list(map(int,before.household_cash));firms=list(map(int,before.firm_cash));gov=before.gov_cash;resource=before.resource;used=0;expected=[]
    living=[p for p,d in enumerate(before.demography.death_steps) if d is None]
    households=sorted({int(before.household_of_agent[p]) for p in living});regions=before.demography.regions
    h=raw.get("housing")
    if h is not None:
        occupied=[0]*c.market_regions
        for household in households:
            r=regions[household];rent=h["rent_cents"][r]
            status="capacity" if occupied[r]>=h["slots"][r] else "unfunded" if cash[household]<rent else "occupied"
            if status=="occupied":occupied[r]+=1;cash[household]-=rent;gov+=rent
            expected.append(dict(kind="housing",household=household,region=r,status=status,cents=rent if status=="occupied" else 0))
    for service in raw.get("services",[]):
        allocated=[0]*c.market_regions;spent=0
        for person in living:
            household=int(before.household_of_agent[person]);r=regions[household]
            eligible=[f for f,active in enumerate(before.firm_active) if active and c.sectors[f//c.firms_per_sector].name==service["sector"] and (f%c.firms_per_sector)%c.market_regions==r]
            provider=min(eligible) if eligible else None;price=service["cost_cents"];units=service["resource_units"]
            checks=[(allocated[r]>=service["capacity"][r],"capacity"),(provider is None,"no_provider"),(spent+price>service["budget_cents"] or price>gov,"unfunded"),(units>resource,"resource")]
            status=next((label for failed,label in checks if failed),"delivered")
            if status=="delivered":
                allocated[r]+=1;spent+=price;gov-=price;firms[provider]+=price;resource-=units;used+=units
            expected.append(dict(kind="service",service=service["name"],person=person,household=household,region=r,status=status,provider=provider if status=="delivered" else None,cents=price if status=="delivered" else 0,resource_units=units if status=="delivered" else 0))
    if events!=expected or cash!=list(after.household_cash) or firms!=list(after.firm_cash) or gov!=after.gov_cash or resource!=after.resource or before.cumulative_resource_extracted+used!=after.cumulative_resource_extracted or before.total_money()!=after.total_money():
        raise AssertionError("independent public-service allocation discrepancy")
    if before.demography!=after.demography or before.loans!=after.loans or before.bank!=after.bank or before.fiscal!=after.fiscal or not np.array_equal(before.inventory,after.inventory):
        raise AssertionError("service changed unrelated title or stock")

def metrics(events,c):
    occupied=[e for e in events if e["kind"]=="housing" and e["status"]=="occupied"]
    delivered=[e for e in events if e["kind"]=="service" and e["status"]=="delivered"]
    return dict(housing_occupied=len(occupied),housing_unserved=sum(e["kind"]=="housing" and e["status"]!="occupied" for e in events),
        housing_rent_cents=sum(e["cents"] for e in occupied),public_service_sessions={s["name"]:sum(e["service"]==s["name"] for e in delivered) for s in c.public_services.get("services",[])},
        public_service_denied=sum(e["kind"]=="service" and e["status"]!="delivered" for e in events),public_service_spending_cents=sum(e["cents"] for e in delivered),public_service_resource_units=sum(e["resource_units"] for e in delivered))
