"""Opt-in demographic configuration and stable person/household registry."""
from dataclasses import dataclass, asdict
import numpy as np

MAX_IDS=1_000_000

def integer(x,lo=0,hi=2**63-1):
    if type(x) is not int or not lo<=x<=hi:
        raise ValueError("invalid demographic integer")
    return x

def validate_config(raw,c):
    if type(raw) is not dict or set(raw)-{"version","periods_per_year","initial_age_years","adult_age_years","max_people","max_households","events"} or type(raw.get("version")) is not int or raw["version"]!=1:
        raise ValueError("invalid demography configuration")
    py=integer(raw.get("periods_per_year",12),1,366)
    integer(raw.get("adult_age_years",18),0,150)
    ages=raw.get("initial_age_years",30)
    if type(ages) is list:
        if len(ages)!=c.population:raise ValueError("initial age vector length")
        for a in ages:integer(a,0,150)
    else:integer(ages,0,150)
    integer(raw.get("max_people",MAX_IDS),c.population,MAX_IDS)
    integer(raw.get("max_households",MAX_IDS),(c.population+c.household_size-1)//c.household_size,MAX_IDS)
    events=raw.get("events",[])
    if type(events) is not list or len(events)>MAX_IDS:raise ValueError("invalid event list")
    last=-1
    for e in events:
        if type(e) is not dict:raise ValueError("invalid event")
        keys={"birth":{"step","kind","household"},"death":{"step","kind","person"},"formation":{"step","kind","person","endowment_cents"}}.get(e.get("kind"))
        if keys is None or set(e)!=keys:raise ValueError("invalid demographic event fields")
        t=integer(e["step"],0,2**31-1)
        if t<last:raise ValueError("event order")
        last=t
        for key in keys-{"step","kind"}:integer(e[key],0,MAX_IDS-1 if key!="endowment_cents" else 2**63-1)
    return py

@dataclass
class DemographicState:
    birth_steps:list
    death_steps:list
    labor_preferences:list
    heirs:list
    regions:list
    cursor:int=0

    @classmethod
    def initial(cls,s,c,regions):
        py=validate_config(c.demography,c)
        ages=c.demography.get("initial_age_years",30)
        if type(ages) is int:ages=[ages]*c.population
        return cls([-a*py for a in ages],[None]*len(ages),list(map(bool,s.participation)),[None]*len(regions),list(map(int,regions)))

    def to_dict(self):return asdict(self)

    @classmethod
    def from_dict(cls,raw):
        if type(raw) is not dict or set(raw)!=set(cls.__dataclass_fields__):raise ValueError("invalid demographic checkpoint")
        return cls(**raw)

    def alive(self):return np.array([x is None for x in self.death_steps],dtype=bool)
    def active_households(self):return np.array([i for i,x in enumerate(self.heirs) if x is None],dtype=np.int64)

    def beneficiary(self,h):
        seen=set()
        while h!=-1 and self.heirs[h] is not None:
            if h in seen:raise ValueError("cyclic inheritance")
            seen.add(h);h=self.heirs[h]
        return h

    def validate(self,s,c):
        py=validate_config(c.demography,c)
        if not all(type(x) is list for x in (self.birth_steps,self.death_steps,self.labor_preferences,self.heirs,self.regions)):raise ValueError("invalid demographic vectors")
        n,h=len(self.birth_steps),len(self.heirs)
        if not c.population<=n<=c.demography.get("max_people",MAX_IDS) or not (c.population+c.household_size-1)//c.household_size<=h<=c.demography.get("max_households",MAX_IDS):raise ValueError("identity capacity")
        if len(self.death_steps)!=n or len(self.labor_preferences)!=n or len(self.regions)!=h:raise ValueError("demographic lengths")
        for b,d,p in zip(self.birth_steps,self.death_steps,self.labor_preferences):
            integer(b,-150*py,s.step)
            if d is not None:integer(d,max(0,b),s.step)
            if type(p) is not bool:raise ValueError("invalid labor preference")
        for k in self.heirs:
            if k is not None:integer(k,-1,h-1)
        for i,k in enumerate(self.heirs):
            if k is not None:self.beneficiary(i)
        for r in self.regions:integer(r,0,c.market_regions-1)
        alive=self.alive()
        if set(map(int,s.household_of_agent[alive]))!=set(map(int,self.active_households())):raise ValueError("estate membership mismatch")
        if np.any(s.participation[~alive]) or np.any(s.last_employment[~alive]!=-1):raise ValueError("deceased person employed")
        events=c.demography.get("events",[])
        integer(self.cursor,0,len(events))
        if self.cursor!=sum(e["step"]<s.step for e in events):raise ValueError("demographic cursor mismatch")
