"""Prospective institutional enactment, bounded fiscal instruments and public projects."""
from copy import deepcopy
from dataclasses import replace
from civitas.numeric import checked_i64,I64_MAX

def enabled(c):
    return c.governance is not None and c.governance.get("enactment",False)

def current(s,c):
    """Last enacted rule wins by effective time, then lexical proposal ID."""
    result={}
    if not enabled(c):return result
    for p in sorted(c.governance["proposals"],key=lambda p:(p["effective_step"],p["id"])):
        e=s.governance.records.get(p["id"],{}).get("enactment")
        if e is None or e["status"]!="enacted":continue
        a=e["action"]
        result[a["kind"]+(":"+a["service"] if "service" in a else "")]=a["value"]
    return result

def effective(s,c):
    values=current(s,c)
    if not values:return c,values
    kw={}
    for k,target in (("tax_rate_bps","tax_rate"),("redistribution_bps","redistribution_share"),("transfer_recipient_bps","transfer_recipient_fraction")):
        if k in values:kw[target]=values[k]/10000
    if c.fiscal is not None:
        raw=deepcopy(c.fiscal)
        if "transfer_budget_cents" in values:raw["transfer_budget_cents"]=values["transfer_budget_cents"]
        if "transfer_recipient_bps" in values:raw["recipient_fraction_bps"]=values["transfer_recipient_bps"]
        kw["fiscal"]=raw
    if c.public_services is not None:
        raw=deepcopy(c.public_services)
        for service in raw.get("services",[]):
            key="service_budget_cents:"+service["name"]
            if key in values:service["budget_cents"]=values[key]
        kw["public_services"]=raw
    return replace(c,**kw),values

def advance(s,c):
    from civitas.governance import is_open
    if not enabled(c):return []
    bodies={b["id"]:b for b in c.governance["institutions"]}
    events=[]
    for p in sorted(c.governance["proposals"],key=lambda p:p["id"]):
        if p["effective_step"]!=s.step:continue
        r=s.governance.records[p["id"]]
        if r["status"]!="decided":continue
        a=deepcopy(p["options"][r["election"]["winner"]]);kind=a["kind"];b=bodies[p["institution"]]
        e=dict(at_step=s.step,action=a,status="enacted",reason=None,provider=None,cents=0,resource_units=0,units=0)
        if not is_open(b,s.step):e.update(status="rejected",reason="institution_closed")
        elif kind=="none":e["status"]="no_change"
        elif kind=="project":
            k=next(i for i,q in enumerate(c.sectors) if q.name==a["sector"])
            provider=next((f for f in range(k*c.firms_per_sector,(k+1)*c.firms_per_sector) if (f%c.firms_per_sector)%c.market_regions==a["region"] and s.firm_active[f]),None)
            if provider is None:e.update(status="rejected",reason="no_provider")
            elif a["cents"]>s.gov_cash:e.update(status="rejected",reason="unfunded")
            elif a["resource_units"]>s.resource:e.update(status="rejected",reason="resource")
            elif int(s.firm_cash[provider])>I64_MAX-a["cents"] or s.cumulative_resource_extracted>I64_MAX-a["resource_units"]:
                e.update(status="rejected",reason="capacity")
            else:
                s.transfer("government",0,"firm",provider,a["cents"],"governance_project")
                s.resource-=a["resource_units"];s.cumulative_resource_extracted=checked_i64(s.cumulative_resource_extracted+a["resource_units"],nonnegative=True)
                e.update(status="executed",provider=provider,cents=a["cents"],resource_units=a["resource_units"],units=a["units"])
        r["enactment"]=e
        events.append(dict(kind="enactment",proposal=p["id"],institution=p["institution"],**deepcopy(e)))
    return events

def validate_record(p,r,s,c):
    from civitas.governance import is_open
    e=r["enactment"]
    fields={"at_step","action","status","reason","provider","cents","resource_units","units"}
    if type(e) is not dict or set(e)!=fields or type(e["at_step"]) is not int or e["at_step"]!=p["effective_step"] or e["action"]!=p["options"][r["election"]["winner"]]:
        raise ValueError("invalid enactment checkpoint")
    a=e["action"];kind=a["kind"];b=next(b for b in c.governance["institutions"] if b["id"]==p["institution"])
    for k in ("cents","resource_units","units"):
        if type(e[k]) is not int or e[k]<0:raise ValueError("invalid project amount")
    if e["status"]=="executed":
        f=e["provider"]
        if kind!="project" or e["reason"] is not None or not is_open(b,e["at_step"]) or type(f) is not int or not 0<=f<len(s.firm_cash) or c.sectors[f//c.firms_per_sector].name!=a["sector"] or (f%c.firms_per_sector)%c.market_regions!=a["region"] or any(e[k]!=a[k] for k in ("cents","resource_units","units")):
            raise ValueError("invalid project settlement")
        return
    if e["provider"] is not None or any(e[k] for k in ("cents","resource_units","units")):raise ValueError("unexecuted project has settlement")
    if not is_open(b,e["at_step"]):
        if e["status"]!="rejected" or e["reason"]!="institution_closed":raise ValueError("closed institution enacted policy")
    elif kind=="project":
        if e["status"]!="rejected" or e["reason"] not in {"no_provider","unfunded","resource","capacity"}:raise ValueError("invalid project rejection")
    elif e["status"]!=("no_change" if kind=="none" else "enacted") or e["reason"] is not None:raise ValueError("invalid rule enactment")

def audit(before,after,events,c):
    """Replay authorization and each counterparty/resource settlement independently."""
    records=deepcopy(before.governance.records);expected=[]
    gov=int(before.gov_cash);cash=list(map(int,before.firm_cash));stock=int(before.resource);extracted=before.cumulative_resource_extracted
    for p in sorted(c.governance["proposals"],key=lambda x:x["id"]):
        if p["effective_step"]!=before.step:continue
        r=records[p["id"]]
        if r["status"]!="decided":continue
        a=p["options"][r["election"]["winner"]];body=next(b for b in c.governance["institutions"] if b["id"]==p["institution"])
        kind=a["kind"];reason=None;provider=None;status="enacted";cents=units=resource=0
        if before.step<body["open_step"] or body["close_step"] is not None and before.step>=body["close_step"]:reason="institution_closed"
        elif kind=="none":status="no_change"
        elif kind=="project":
            candidates=[i for i,on in enumerate(before.firm_active) if on and c.sectors[i//c.firms_per_sector].name==a["sector"] and (i%c.firms_per_sector)%c.market_regions==a["region"]]
            if not candidates:reason="no_provider"
            elif gov<a["cents"]:reason="unfunded"
            elif stock<a["resource_units"]:reason="resource"
            elif cash[min(candidates)]+a["cents"]>I64_MAX or extracted+a["resource_units"]>I64_MAX:reason="capacity"
            else:
                provider=min(candidates);cents=a["cents"];resource=a["resource_units"];units=a["units"];status="executed"
                gov-=cents;cash[provider]+=cents;stock-=resource;extracted+=resource
        if reason is not None:status="rejected"
        row=dict(at_step=before.step,action=a,status=status,reason=reason,provider=provider,cents=cents,resource_units=resource,units=units)
        r["enactment"]=row;expected.append(dict(kind="enactment",proposal=p["id"],institution=p["institution"],**row))
    if events!=expected or records!=after.governance.records or gov!=after.gov_cash or cash!=list(after.firm_cash) or stock!=after.resource or extracted!=after.cumulative_resource_extracted or before.total_money()!=after.total_money():
        raise AssertionError("independent fiscal enactment replay discrepancy")
    if list(before.household_cash)!=list(after.household_cash) or list(before.household_savings)!=list(after.household_savings) or before.loans!=after.loans or before.bank!=after.bank or before.fiscal!=after.fiscal:
        raise AssertionError("public project changed unrelated claims")

def audit_execution(s,period,c,values):
    """Check enacted payroll rates against the actual transaction stream, if traced."""
    if not s.trace_enabled:return
    from collections import defaultdict
    wages=defaultdict(int);taxes=defaultdict(int);transfers=defaultdict(int)
    for t in period.transactions:
        if t["reason"]=="wages":wages[t["destination_id"]]+=t["cents"]
        elif t["reason"]=="wage_tax":taxes[t["source_id"]]+=t["cents"]
        elif t["reason"]=="transfer":transfers[t["destination_id"]]+=t["cents"]
    if "tax_rate_bps" in values:
        expected={h:n*values["tax_rate_bps"]//10000 for h,n in wages.items() if n*values["tax_rate_bps"]//10000}
        if dict(taxes)!=expected:raise AssertionError("enacted tax rate differs from actual tax settlement")
    total_tax=sum(taxes.values())
    if "redistribution_bps" in values and "transfer_recipient_bps" not in values:
        expected=total_tax*values["redistribution_bps"]//10000 if len(s.active_households()) else 0
        if sum(transfers.values())!=expected:raise AssertionError("enacted redistribution mismatch")
    if "transfer_recipient_bps" in values:
        eligible=(len(s.active_households())*values["transfer_recipient_bps"]+9999)//10000
        if len(transfers)>eligible or (not eligible and transfers):raise AssertionError("enacted transfer eligibility mismatch")
    if "transfer_budget_cents" in values and period.metrics.get("fiscal_transfer_cents",0)>values["transfer_budget_cents"]:
        raise AssertionError("enacted appropriation exceeded")
