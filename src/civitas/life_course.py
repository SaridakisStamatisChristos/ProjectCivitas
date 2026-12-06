"""Synthetic lifecycle participation, funded education and household needs."""
from copy import deepcopy
import numpy as np
from civitas.demography import integer

COHORTS=("child","adult","older")

def validate_config(raw,c):
    if c.demography is None:raise ValueError("life_course requires demography")
    if type(raw) is not dict or set(raw)-{"version","retirement_age_years","needs_bps","education"} or type(raw.get("version")) is not int or raw["version"]!=1:
        raise ValueError("invalid life_course configuration")
    integer(raw.get("retirement_age_years",65),c.demography.get("adult_age_years",18),150)
    needs=raw.get("needs_bps",{})
    if type(needs) is not dict or set(needs)-set(COHORTS):raise ValueError("invalid needs cohorts")
    for group,values in needs.items():
        if type(values) is not dict or set(values)-{q.name for q in c.sectors}:raise ValueError("unknown need sector")
        for value in values.values():integer(value,0,100000)
    edu=raw.get("education")
    if edu is None:return
    if type(edu) is not dict or set(edu)!={"capacity","tuition_cents","skill_gain_bps","sessions"}:raise ValueError("invalid education configuration")
    integer(edu["capacity"],0,1_000_000);integer(edu["tuition_cents"]);integer(edu["skill_gain_bps"],0,1_000_000)
    sessions=edu["sessions"]
    if type(sessions) is not list or len(sessions)>1_000_000:raise ValueError("invalid education schedule")
    seen=set()
    for e in sessions:
        if type(e) is not dict or set(e)!={"step","person","sector"} or e["sector"] not in {q.name for q in c.sectors}:raise ValueError("invalid education session")
        key=(integer(e["step"],0,2**31-1),integer(e["person"],0,999999))
        if key in seen:raise ValueError("one education session per person per period")
        seen.add(key)

def ages(s,c):
    return np.array([(s.step-b)//c.demography.get("periods_per_year",12) for b in s.demography.birth_steps],dtype=np.int64)

def eligibility(s,c):
    return s.demography.alive() & np.array(s.demography.labor_preferences,dtype=bool) & (ages(s,c)>=c.demography.get("adult_age_years",18)) & (ages(s,c)<c.life_course.get("retirement_age_years",65))

def demand(s,c):
    """Mean synthetic cohort multiplier within each living household, capped at one purchase attempt."""
    active=s.demography.alive();a=ages(s,c);h=len(s.household_cash)
    ids=s.household_of_agent[active]
    n=np.bincount(ids,minlength=h)
    result=[]
    needs=c.life_course.get("needs_bps",{})
    group=np.where(a<18,0,np.where(a<65,1,2))
    for sector in c.sectors:
        scales=np.array([needs.get(key,{}).get(sector.name,10000) for key in COHORTS],dtype=np.float64)
        total=np.bincount(ids,weights=scales[group[active]],minlength=h)
        mean=np.divide(total,n,out=np.zeros(h),where=n!=0)
        result.append(np.minimum(1,sector.demand_probability*mean/10000))
    return result

def advance(s,c):
    s.participation[:]=eligibility(s,c)
    edu=c.life_course.get("education")
    if edu is None:return []
    events=[];sectors={q.name:i for i,q in enumerate(c.sectors)}
    seats=edu["capacity"]
    for e in sorted((x for x in edu["sessions"] if x["step"]==s.step),key=lambda x:x["person"]):
        p=e["person"];k=sectors[e["sector"]]
        base=dict(person=p,sector=e["sector"])
        if p>=len(s.participation) or not s.demography.alive()[p]:
            events.append(dict(**base,status="ineligible",cents=0));continue
        h=int(s.household_of_agent[p])
        if seats==0:
            events.append(dict(**base,status="capacity",cents=0));continue
        tuition=edu["tuition_cents"]
        if int(s.household_cash[h])<tuition:
            events.append(dict(**base,status="unfunded",cents=0));continue
        old=float(s.skills[p,k]);new=min(100.0,old+edu["skill_gain_bps"]/10000)
        if tuition:s.transfer("household",h,"government",0,tuition,"education_tuition")
        s.skills[p,k]=new;s.participation[p]=False
        seats-=1
        events.append(dict(**base,status="completed",household=h,cents=tuition,skill_before=old,skill_after=new))
    return events

def audit(before,after,events,c):
    """Independent capacity, eligibility, monetary and skill replay."""
    raw=c.life_course;edu=raw.get("education")
    cash=list(map(int,before.household_cash));gov=before.gov_cash
    skills=before.skills.copy()
    py=c.demography.get("periods_per_year",12)
    people=[i for i,d in enumerate(before.demography.death_steps) if d is None]
    living=set(people)
    participation=np.array([i in living and before.demography.labor_preferences[i] and c.demography.get("adult_age_years",18)<=((before.step-b)//py)<raw.get("retirement_age_years",65) for i,b in enumerate(before.demography.birth_steps)],dtype=bool)
    expected=[]
    if edu is not None:
        seats=edu["capacity"]
        for e in sorted((e for e in edu["sessions"] if e["step"]==before.step),key=lambda e:e["person"]):
            p=e["person"];k=next(j for j,q in enumerate(c.sectors) if q.name==e["sector"])
            row=dict(person=p,sector=e["sector"])
            if p not in living:expected.append(dict(**row,status="ineligible",cents=0));continue
            h=int(before.household_of_agent[p])
            if not seats:expected.append(dict(**row,status="capacity",cents=0));continue
            n=edu["tuition_cents"]
            if cash[h]<n:expected.append(dict(**row,status="unfunded",cents=0));continue
            old=float(skills[p,k]);new=min(100.0,old+edu["skill_gain_bps"]/10000)
            expected.append(dict(**row,status="completed",household=h,cents=n,skill_before=old,skill_after=new))
            cash[h]-=n;gov+=n;skills[p,k]=new;participation[p]=False;seats-=1
    if expected!=events or cash!=list(after.household_cash) or gov!=after.gov_cash or not np.array_equal(skills,after.skills) or not np.array_equal(participation,after.participation) or before.total_money()!=after.total_money():
        raise AssertionError("independent education replay discrepancy")

def cohort_skill_metrics(s,c):
    alive=s.demography.alive();a=ages(s,c)
    masks={"child":alive&(a<18),"adult":alive&(a>=18)&(a<65),"older":alive&(a>=65)}
    return dict(cohort_skill_mean={k:float(s.skills[v].mean()) if v.any() else None for k,v in masks.items()},
                cohort_skill_sd={k:float(s.skills[v].std()) if v.any() else None for k,v in masks.items()},
                living_skill_sd=float(s.skills[alive].std()) if alive.any() else None)
