"""Bounded diffusion and paid, prospective adoption of exact technique revisions."""
from collections import Counter
from copy import deepcopy
import math
from civitas.demography import integer
from civitas.numeric import I64_MAX,floor_stock_fraction
from civitas.research_projects import available_workers,reservations as research_reservations,rights

MODES={"none","open","regional","market"}

def validate_config(raw,c,ids):
    from civitas.technology import identifier
    if c.firm_identity_mode!="legal_entity_v1":raise ValueError("adoption requires stable legal firm identities")
    if type(raw) is not dict or set(raw)!={"mode","requests"} or type(raw["mode"]) is not str or raw["mode"] not in MODES or type(raw["requests"]) is not list or len(raw["requests"])>10000:
        raise ValueError("invalid adoption contract")
    seen=set()
    for r in raw["requests"]:
        fields={"id","step","firm_id","technique","delay","workers","wage_cents","skill_gain_bps","fee_cents","license_cents"}
        if type(r) is not dict or set(r)!=fields:raise ValueError("invalid adoption request")
        i=identifier(r["id"])
        if i in seen:raise ValueError("duplicate adoption request")
        seen.add(i);integer(r["step"],0,2**31-1);integer(r["firm_id"]);integer(r["delay"],1,10000)
        if type(r["technique"]) is not str or r["technique"] not in ids:raise ValueError("unknown adoption technique")
        integer(r["workers"],1,1000000);integer(r["wage_cents"],1,I64_MAX)
        integer(r["skill_gain_bps"],0,10000);integer(r["fee_cents"],0,I64_MAX);integer(r["license_cents"],0,I64_MAX)
        if r["workers"]*r["wage_cents"]+r["fee_cents"]+r["license_cents"]>I64_MAX:raise ValueError("adoption cost overflow")

def slot_of(s,firm):
    return next((i for i,v in enumerate(s.firm_registry.active_ids) if v==firm),None)

def active_techniques(s,step=None):
    """Only active legal identities inherit their own completed adoption."""
    if s.technology is None or s.technology.adoption is None:return {}
    t=s.step if step is None else step
    result={}
    for i,r in sorted(s.technology.adoption.items(),key=lambda x:(x[1]["complete_at"],x[0])):
        if r["status"]=="adopted" and r["complete_at"]<=t and r["firm_id"] in s.firm_registry.active_ids:
            result[r["firm_id"]]=r["technique"]
    return result

def training_workers(s,step):
    if s.technology is None or s.technology.adoption is None:return set()
    return {p["person"] for r in s.technology.adoption.values() if r["at_step"]==step for p in r["training"]}

def known_origin(s,name):
    for r in (s.technology.research or {}).values():
        if r["technique"]==name and r["status"]=="success":return r["firm_id"]
    return None

def access(s,c,r,slot):
    """Return denial or a specific licensed counterparty and exact price."""
    mode=c.technology["adoption"]["mode"];name=r["technique"];firm=r["firm_id"]
    if mode=="none":return "diffusion_disabled",None,0
    from civitas.societies import knowledge_allowed
    if not knowledge_allowed(s,c,name,slot,s.step):return "society_embargo",None,0
    owner=rights(s,c,name)
    if owner!="open" and owner!=firm:
        sponsor=slot_of(s,owner)
        if mode!="market" or sponsor is None or not r["license_cents"]:return "exclusive_right",None,0
        return None,sponsor,r["license_cents"]
    if mode=="regional":
        origin=known_origin(s,name)
        if origin is not None and origin!=firm:
            region=(slot%c.firms_per_sector)%c.market_regions
            peers=set()
            if origin in s.firm_registry.active_ids:peers.add(origin)
            peers.update(i for i,t in active_techniques(s,s.step-1).items() if t==name)
            if not any((slot_of(s,i)%c.firms_per_sector)%c.market_regions==region for i in peers):return "no_regional_source",None,0
    return None,None,0

def compatible(s,c,slot,name,used):
    from civitas.technology import registry
    if slot is None:return "inactive"
    t=registry(c)[name];sec=slot//c.firms_per_sector
    if c.sectors[sec].name!=t["sector"]:return "sector"
    cap=int(s.firm_capital[slot])-int(floor_stock_fraction(s.firm_capital,c.capital_depreciation_rate)[slot])
    _,reserved=research_reservations(s,s.step)
    if cap-reserved.get(slot,0)<t["capital_min_units"]:return "capital"
    if not available_workers(s,c,slot,t,used):return "skill"
    return None

def plan_start(s,c,q,used):
    from civitas.technology import registry
    name=q["technique"];firm=q["firm_id"];slot=slot_of(s,firm);t=registry(c)[name]
    r=dict(at_step=s.step,complete_at=s.step+q["delay"],firm_id=firm,slot=slot,technique=name,status="denied",reason=None,
           training=[],payments=[],fee_cents=0,license_cents=0,licensor=None,cents=0)
    if c.technology["adoption"]["mode"]=="none":r["reason"]="diffusion_disabled"
    elif slot is None:r["reason"]="inactive"
    elif name not in s.technology.available or s.technology.available[name]>=s.step:r["reason"]="unavailable"
    elif any(p not in s.technology.available or s.technology.available[p]>=s.step for p in t["prerequisites"]):r["reason"]="prerequisite"
    elif any(x["firm_id"]==firm and x["status"]=="pending" for x in s.technology.adoption.values()):r["reason"]="pending"
    elif active_techniques(s).get(firm)==name:r["reason"]="already_adopted"
    elif c.sectors[slot//c.firms_per_sector].name!=t["sector"]:r["reason"]="sector"
    else:
        denied,licensor,license=access(s,c,q,slot)
        if denied:r["reason"]=denied;return r
        cap=int(s.firm_capital[slot])-int(floor_stock_fraction(s.firm_capital,c.capital_depreciation_rate)[slot])
        _,reserved=research_reservations(s,s.step)
        if cap-reserved.get(slot,0)<t["capital_min_units"]:r["reason"]="capital";return r
        sec=slot//c.firms_per_sector
        selected=available_workers(s,c,slot,dict(t,skill_floor_bps=0),used)[:q["workers"]]
        total=q["workers"]*q["wage_cents"]+q["fee_cents"]+license
        if len(selected)<q["workers"]:r["reason"]="labor"
        elif int(s.firm_cash[slot])<total:r["reason"]="unfunded"
        else:
            payments=Counter(int(s.household_of_agent[p]) for p in selected)
            amounts={h:n*q["wage_cents"] for h,n in payments.items()}
            if any(int(s.household_cash[h])+n>I64_MAX for h,n in amounts.items()) or s.gov_cash+q["fee_cents"]>I64_MAX or (licensor is not None and int(s.firm_cash[licensor])+license>I64_MAX):
                r["reason"]="capacity"
            else:
                training=[dict(person=p,before=float(s.skills[p,sec]),after=min(100.0,float(s.skills[p,sec])*(1+q["skill_gain_bps"]/10000))) for p in selected]
                r.update(status="pending",reason=None,training=training,payments=[dict(household=h,cents=n) for h,n in sorted(amounts.items())],fee_cents=q["fee_cents"],license_cents=license,licensor=licensor,cents=total)
    return r

def plan_finish(s,c,r,used):
    slot=slot_of(s,r["firm_id"])
    reason=compatible(s,c,slot,r["technique"],used)
    return dict(r,status="adopted" if reason is None else "cancelled",reason=reason)

def advance(s,c):
    events=[];history=s.technology.adoption
    used=set(research_reservations(s,s.step)[0])
    for i,r in sorted(history.items()):
        if r["status"]=="pending" and r["complete_at"]==s.step:
            row=plan_finish(s,c,r,used);history[i]=row
            events.append(dict(kind="adoption_finish",request=i,**deepcopy(row)))
    for q in sorted(c.technology["adoption"]["requests"],key=lambda x:x["id"]):
        if q["step"]!=s.step:continue
        row=plan_start(s,c,q,used);history[q["id"]]=row
        if row["status"]=="pending":
            slot=row["slot"];sec=slot//c.firms_per_sector
            for p in row["payments"]:s.transfer("firm",slot,"household",p["household"],p["cents"],"adoption_training")
            if row["fee_cents"]:s.transfer("firm",slot,"government",0,row["fee_cents"],"adoption_fee")
            if row["license_cents"]:s.transfer("firm",slot,"firm",row["licensor"],row["license_cents"],"technology_license")
            for p in row["training"]:s.skills[p["person"],sec]=p["after"];used.add(p["person"])
        events.append(dict(kind="adoption_start",request=q["id"],**deepcopy(row)))
    return events

def audit(before,after,events,c):
    """Reconstruct authorization using shared pure plans; replay settlement independently."""
    import numpy as np
    shadow=deepcopy(before);history=shadow.technology.adoption
    used=set(research_reservations(shadow,shadow.step)[0]);expected=[]
    for i,r in sorted(history.items()):
        if r["status"]=="pending" and r["complete_at"]==shadow.step:
            updated=plan_finish(shadow,c,r,used);history[i]=updated
            expected.append(dict(kind="adoption_finish",request=i,**deepcopy(updated)))
    for q in sorted(c.technology["adoption"]["requests"],key=lambda x:x["id"]):
        if q["step"]!=shadow.step:continue
        row=plan_start(shadow,c,q,used);history[q["id"]]=row
        if row["status"]=="pending":
            f=row["slot"];sec=f//c.firms_per_sector
            assert row["cents"]==sum(p["cents"] for p in row["payments"])+row["fee_cents"]+row["license_cents"]
            shadow.firm_cash[f]-=row["cents"];shadow.gov_cash+=row["fee_cents"]
            if row["license_cents"]:shadow.firm_cash[row["licensor"]]+=row["license_cents"]
            for p in row["payments"]:shadow.household_cash[p["household"]]+=p["cents"]
            for p in row["training"]:
                assert p["person"] not in used
                shadow.skills[p["person"],sec]=p["after"];used.add(p["person"])
        expected.append(dict(kind="adoption_start",request=q["id"],**deepcopy(row)))
    if events!=expected or history!=after.technology.adoption or shadow.gov_cash!=after.gov_cash or not np.array_equal(shadow.firm_cash,after.firm_cash) or not np.array_equal(shadow.household_cash,after.household_cash) or not np.array_equal(shadow.skills,after.skills) or before.total_money()!=after.total_money() or before.resource!=after.resource or not np.array_equal(before.firm_capital,after.firm_capital) or not np.array_equal(before.inventory,after.inventory):
        raise AssertionError("independent adoption settlement mismatch")

def validate_state(s,c):
    """Check history shape, dates, title, known prerequisites, exact funded costs."""
    from civitas.technology import registry
    history=s.technology.adoption;raw=c.technology["adoption"];ids=registry(c)
    due={q["id"]:q for q in raw["requests"] if q["step"]<s.step}
    if set(history)!=set(due):raise ValueError("adoption history incomplete")
    used={};pending={}
    for i,r in sorted(history.items(),key=lambda x:(due[x[0]]["step"],x[0])):
        q=due[i];date=q["step"];name=q["technique"];firm=q["firm_id"]
        fields={"at_step","complete_at","firm_id","slot","technique","status","reason","training","payments","fee_cents","license_cents","licensor","cents"}
        if type(r) is not dict or set(r)!=fields or r["at_step"]!=date or r["complete_at"]!=date+q["delay"] or r["firm_id"]!=firm or r["technique"]!=name:
            raise ValueError("adoption record identity/date mismatch")
        if r["status"]=="denied":
            if r["reason"] not in {"diffusion_disabled","inactive","unavailable","prerequisite","pending","already_adopted","sector","exclusive_right","no_regional_source","society_embargo","capital","labor","unfunded","capacity"} or r["training"]!=[] or r["payments"]!=[] or r["licensor"] is not None or any(r[k]!=0 for k in ("fee_cents","license_cents","cents")):raise ValueError("invalid denied adoption")
            continue
        if raw["mode"]=="none" or r["status"] not in ("pending","adopted","cancelled") or ((r["complete_at"]>=s.step)!=(r["status"]=="pending")) or (r["status"]=="cancelled" and r["reason"] not in {"inactive","sector","capital","skill"}) or (r["status"]!="cancelled" and r["reason"] is not None):
            raise ValueError("invalid adoption lifecycle")
        if name not in s.technology.available or s.technology.available[name]>=date or any(p not in s.technology.available or s.technology.available[p]>=date for p in ids[name]["prerequisites"]):raise ValueError("adoption preceded knowledge")
        if not 0<=firm<len(s.firm_registry.records):raise ValueError("unknown adopting legal entity")
        legal=s.firm_registry.records[firm];slot=r["slot"]
        if legal.slot!=slot or legal.opened_step>date or (legal.closed_step is not None and legal.closed_step<=date) or c.sectors[legal.sector].name!=ids[name]["sector"]:raise ValueError("adoption title mismatch")
        if r["status"]=="adopted" and legal.closed_step is not None and legal.closed_step<=r["complete_at"]:raise ValueError("adopted after closure")
        if pending.get(firm,-1)>date:raise ValueError("overlapping adoption transitions")
        pending[firm]=r["complete_at"]
        from civitas.societies import knowledge_allowed
        if not knowledge_allowed(s,c,name,slot,date):raise ValueError("historically prohibited knowledge exchange")
        owner=rights(s,c,name);license=q["license_cents"] if owner!="open" and owner!=firm else 0
        if license:
            if raw["mode"]!="market" or owner>=len(s.firm_registry.records):raise ValueError("unauthorized license")
            sponsor=s.firm_registry.records[owner]
            if sponsor.opened_step>date or (sponsor.closed_step is not None and sponsor.closed_step<=date) or r["licensor"]!=sponsor.slot:raise ValueError("invalid historical license counterparty")
        elif r["licensor"] is not None or owner!="open" and owner!=firm:raise ValueError("exclusive knowledge without paid license")
        if r["license_cents"]!=license or r["fee_cents"]!=q["fee_cents"] or r["cents"]!=q["workers"]*q["wage_cents"]+license+q["fee_cents"]:raise ValueError("adoption cost mismatch")
        if type(r["training"]) is not list or len(r["training"])!=q["workers"] or type(r["payments"]) is not list:raise ValueError("invalid training history")
        people=[]
        for p in r["training"]:
            if type(p) is not dict or set(p)!={"person","before","after"}:raise ValueError("invalid training event")
            person=integer(p["person"],0,len(s.participation)-1);people.append(person)
            v=p["before"]
            if type(v) not in (int,float) or not math.isfinite(v) or not 0<=v<=100 or p["after"]!=min(100.0,v*(1+q["skill_gain_bps"]/10000)):raise ValueError("invalid training skill gain")
        reserved=used.setdefault(date,set(research_reservations(s,date)[0]))
        if people!=sorted(set(people)) or reserved.intersection(people):raise ValueError("duplicate training labor")
        reserved.update(people)
        hh=[]
        for p in r["payments"]:
            if type(p) is not dict or set(p)!={"household","cents"}:raise ValueError("invalid training payment")
            hh.append(integer(p["household"],0,len(s.household_cash)-1));integer(p["cents"],1,I64_MAX)
        if hh!=sorted(set(hh)) or sum(p["cents"] for p in r["payments"])!=q["workers"]*q["wage_cents"]:raise ValueError("training payroll mismatch")
