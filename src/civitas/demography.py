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

    def cohort_metrics(self,step,c):
        ages=[(step-b)//c.demography.get("periods_per_year",12) for b,d in zip(self.birth_steps,self.death_steps) if d is None]
        return dict(demography_children=sum(a<18 for a in ages),demography_working_age=sum(18<=a<65 for a in ages),demography_older=sum(a>=65 for a in ages),demography_estates=sum(h is not None for h in self.heirs))

def advance(s,c):
    """Opening lifecycle events; estates keep titles and distribute realized cash."""
    d=s.demography;raw=c.demography;events=[];alive=d.alive().tolist()
    def transfer(src,h,dst,k,n,reason):
        if n:
            s.transfer(src,h,dst,k,n,reason)
            events.append(dict(kind="cash",source=src,source_id=h,destination=dst,destination_id=k,cents=n,reason=reason))
    def dissolve(h):
        living=sorted({int(x) for a,x in zip(alive,s.household_of_agent) if a})
        if h not in living and d.heirs[h] is None:
            d.heirs[h]=living[0] if living else -1
            events.append(dict(kind="dissolution",household=h,heir=d.heirs[h]))
    schedule=raw.get("events",[])
    while d.cursor<len(schedule) and schedule[d.cursor]["step"]==s.step:
        e=schedule[d.cursor];kind=e["kind"]
        if kind=="birth":
            h=e["household"]
            if h>=len(d.heirs) or d.heirs[h] is not None or len(alive)>=raw.get("max_people",MAX_IDS):raise ValueError("birth requires living household and capacity")
            p=len(alive)
            rng=np.random.default_rng(np.random.SeedSequence([c.seed,p,37114]))
            pref=bool(rng.random()<c.labor_participation)
            d.birth_steps.append(s.step);d.death_steps.append(None);d.labor_preferences.append(pref);alive.append(True)
            s.household_of_agent=np.append(s.household_of_agent,np.int64(h))
            s.participation=np.append(s.participation,False)
            s.last_employment=np.append(s.last_employment,np.int32(-1))
            s.skills=np.concatenate((s.skills,np.ones((1,len(c.sectors)))))
            events.append(dict(kind="birth",person=p,household=h,birth_step=s.step,labor_preference=pref))
        else:
            p=e["person"]
            if p>=len(alive) or not alive[p]:raise ValueError("event requires living person")
            h=int(s.household_of_agent[p])
            if kind=="death":
                d.death_steps[p]=s.step;alive[p]=False;s.participation[p]=False;s.last_employment[p]=-1
                events.append(dict(kind="death",person=p,household=h,death_step=s.step))
            else:
                if len(d.heirs)>=raw.get("max_households",MAX_IDS):raise ValueError("household capacity exhausted")
                k=len(d.heirs);d.heirs.append(None);d.regions.append(d.regions[h])
                for name in ("household_cash","household_savings","household_loan_assets_cents"):
                    setattr(s,name,np.append(getattr(s,name),np.int64(0)))
                if s.bank is not None:s.bank.deposits.append(0);s.bank.requests.append(0)
                s.household_of_agent[p]=k
                events.append(dict(kind="formation",person=p,origin=h,household=k,region=d.regions[k]))
                transfer("household",h,"household",k,e["endowment_cents"],"household_endowment")
            dissolve(h)
        d.cursor+=1
    for h,k in enumerate(d.heirs):
        if k is not None:
            beneficiary=d.beneficiary(h)
            for account,balances in (("household",s.household_cash),("savings",s.household_savings)):
                transfer(account,h,account if beneficiary!=-1 else "government",beneficiary if beneficiary!=-1 else 0,int(balances[h]),"estate_distribution")
    adult=raw.get("adult_age_years",18)*raw.get("periods_per_year",12)
    s.participation[:]=[a and p and s.step-b>=adult for a,p,b in zip(alive,d.labor_preferences,d.birth_steps)]
    return events
