"""Synthetic organization contracts: title, control, surplus are separate."""
from collections import Counter
from copy import deepcopy
import numpy as np
from civitas.demography import integer
from civitas.dividend_policy import creditor_protected_dividend

FORMS={"investor","cooperative","public"}
def enabled(c):return c.governance is not None and "organizations" in c.governance

def validate_contract(raw):
    if type(raw) is not dict or set(raw)!={"form","default_payout_bps","votes"} or type(raw["form"]) is not str or raw["form"] not in FORMS:
        raise ValueError("invalid organization contract")
    integer(raw["default_payout_bps"],0,10000)
    if type(raw["votes"]) is not list or len(raw["votes"])>1_000_000:raise ValueError("invalid organization votes")
    if raw["form"]=="public" and raw["votes"]:raise ValueError("public treasury authority has no private ballots")
    seen=set()
    for b in raw["votes"]:
        if type(b) is not dict or set(b)!={"voter","payout_bps"}:raise ValueError("invalid surplus ballot")
        voter=integer(b["voter"],0,999999);integer(b["payout_bps"],0,10000)
        if voter in seen:raise ValueError("duplicate surplus ballot")
        seen.add(voter)

def validate_config(raw,c):
    from civitas.governance import identifier
    if c.firm_identity_mode!="legal_entity_v1" or not c.cost_basis_accounting_enabled:
        raise ValueError("organizations require legal firms and historical cost accounting")
    if type(raw) is not dict or set(raw)!={"version","initial","transitions"} or type(raw["version"]) is not int or raw["version"]!=1:
        raise ValueError("invalid organizations schema")
    n=c.firms_per_sector*len(c.sectors)
    if type(raw["initial"]) is not list or len(raw["initial"])>n or type(raw["transitions"]) is not list or len(raw["transitions"])>10000:
        raise ValueError("organization schedule capacity")
    seen=set()
    for row in raw["initial"]:
        if type(row) is not dict or set(row)!={"firm_id","contract"}:raise ValueError("invalid initial organization")
        i=integer(row["firm_id"],0,n-1)
        if i in seen:raise ValueError("duplicate initial legal firm")
        seen.add(i);validate_contract(row["contract"])
        if row["contract"]["form"]!="public" and c.population==0:raise ValueError("private organization needs private equity holders")
    seen=set();dates=set()
    for row in raw["transitions"]:
        if type(row) is not dict or set(row)!={"id","step","firm_id","contract"}:raise ValueError("invalid organization transition")
        i=identifier(row["id"]);step=integer(row["step"],1,2**31-1);firm=integer(row["firm_id"])
        if i in seen or (step,firm) in dates:raise ValueError("duplicate organization transition")
        seen.add(i);dates.add((step,firm));validate_contract(row["contract"])
        if row["contract"]["form"]=="public":raise ValueError("public title is assigned only at genesis; no uncompensated conversion")

def public_ids(c):
    return {r["firm_id"] for r in c.governance["organizations"]["initial"] if r["contract"]["form"]=="public"}

def initial(s,c):
    if not enabled(c):return
    owners=list(s.firm_owner_households)
    for row in c.governance["organizations"]["initial"]:
        i=row["firm_id"]
        if row["contract"]["form"]=="public":owners[i]=np.empty(0,dtype=np.int64)
        elif not len(owners[i]):raise ValueError("private organization needs private equity holders")
    s.firm_owner_households=tuple(owners)

def contracts(s,c):
    raw=c.governance["organizations"]
    result={row["firm_id"]:row["contract"] for row in raw["initial"]}
    for row in sorted(raw["transitions"],key=lambda r:(r["step"],r["id"])):
        if s.governance.organization_transitions.get(row["id"],{}).get("status")=="changed":result[row["firm_id"]]=row["contract"]
    return result

def public_slots(s,c):
    if not enabled(c):return None
    ids=public_ids(c)
    return tuple(i for i,f in enumerate(s.firm_registry.active_ids) if f in ids)

def validate_state(s,c,records):
    if type(records) is not dict:raise ValueError("invalid organization records")
    raw=c.governance["organizations"];due={r["id"]:r for r in raw["transitions"] if r["step"]<s.step}
    if set(records)!=set(due):raise ValueError("organization lifecycle mismatch")
    public=public_ids(c)
    for i in public:
        if s.firm_registry.records[i].owners:raise ValueError("public enterprise has private equity title")
    for i,r in records.items():
        row=due[i];firm=row["firm_id"];step=row["step"]
        active=(firm<len(s.firm_registry.records) and s.firm_registry.records[firm].opened_step<step and (s.firm_registry.records[firm].closed_step is None or s.firm_registry.records[firm].closed_step>step))
        reason=("inactive" if not active else "public_title" if firm in public else "no_private_title" if not s.firm_registry.records[firm].owners else None)
        expected=dict(status="changed" if reason is None else "rejected",reason=reason,firm_id=firm,at_step=step,form=row["contract"]["form"])
        if r!=expected:raise ValueError("invalid recorded organization transition")

def advance(s,c):
    events=[];public=public_ids(c)
    for row in sorted(c.governance["organizations"]["transitions"],key=lambda r:r["id"]):
        if row["step"]!=s.step:continue
        i=row["firm_id"]
        reason=("inactive" if i not in s.firm_registry.active_ids else "public_title" if i in public else "no_private_title" if not s.firm_registry.records[i].owners else None)
        event=dict(status="changed" if reason is None else "rejected",reason=reason,firm_id=i,at_step=s.step,form=row["contract"]["form"])
        s.governance.organization_transitions[row["id"]]=event
        events.append(dict(kind="organization_transition",transition=row["id"],**event))
    return events

def audit_transitions(before,after,events,c):
    expected=[];records=deepcopy(before.governance.organization_transitions);public=public_ids(c)
    for r in sorted(c.governance["organizations"]["transitions"],key=lambda r:r["id"]):
        if r["step"]!=before.step:continue
        i=r["firm_id"]
        legal=next((x for x in before.firm_registry.records if x.firm_id==i and x.closed_step is None),None)
        reason="inactive" if legal is None else "public_title" if i in public else "no_private_title" if not legal.owners else None
        e=dict(status="changed" if reason is None else "rejected",reason=reason,firm_id=i,at_step=before.step,form=r["contract"]["form"])
        records[r["id"]]=e;expected.append(dict(kind="organization_transition",transition=r["id"],**e))
    if events!=expected or records!=after.governance.organization_transitions or before.firm_registry!=after.firm_registry or before.total_money()!=after.total_money() or before.resource!=after.resource or list(before.firm_cash)!=list(after.firm_cash) or list(before.household_cash)!=list(after.household_cash) or before.gov_cash!=after.gov_cash:
        raise AssertionError("organization transition changed title or assets")

def plan(s,c,f,contract,profit):
    form=contract["form"];owners=list(map(int,s.firm_owner_households[f]))
    workers=list(map(int,np.flatnonzero(s.last_employment==f)))
    if form=="investor":voters=sorted(set(owners)&set(map(int,s.active_households())));recipients=owners
    elif form=="cooperative":voters=workers;recipients=[int(s.household_of_agent[p]) for p in workers]
    else:voters=[];recipients=[0]
    eligible=set(voters)
    counts=Counter(b["payout_bps"] for b in contract["votes"] if b["voter"] in eligible)
    rate=min(counts,key=lambda k:(-counts[k],k)) if counts else contract["default_payout_bps"]
    cents=creditor_protected_dividend(proposed_cents=max(0,profit)*rate//10000,cash_cents=int(s.firm_cash[f]),
        inventory_basis_cents=int(s.firm_inventory_basis_cents[f])+s.input_basis(f),capital_basis_cents=int(s.firm_capital_basis_cents[f]),
        loan_principal_cents=int(s.firm_loan_liabilities_cents[f])+s.firm_interest(f))
    if not recipients:cents=0
    payments={}
    if recipients:
        q,r=divmod(cents,len(recipients))
        for j,h in enumerate(recipients):
            n=q+int(j<r)
            if n:payments[h]=payments.get(h,0)+n
    return dict(kind="organization_distribution",firm_id=s.firm_registry.active_id(f),slot=f,form=form,authority={"investor":"shareholders","cooperative":"workers","public":"treasury"}[form],
        asset_title="treasury" if form=="public" else "registered_households",eligible=len(voters),votes=sum(counts.values()),payout_bps=rate,earnings_cents=profit,
        cents=cents,destination="government" if form=="public" else "household",payments=[dict(id=h,cents=n) for h,n in sorted(payments.items())])

def audit_plan(s,c,f,contract,profit,event):
    form=contract["form"];owners=[int(h) for h in s.firm_owner_households[f]]
    labor=[p for p,employer in enumerate(s.last_employment) if int(employer)==f and s.demography.death_steps[p] is None]
    living=set(int(s.household_of_agent[p]) for p,d in enumerate(s.demography.death_steps) if d is None)
    if form=="public":voters=[];recipients=[0]
    elif form=="investor":voters=[h for h in owners if h in living];recipients=owners
    else:voters=labor;recipients=[int(s.household_of_agent[p]) for p in labor]
    rates=Counter(b["payout_bps"] for b in contract["votes"] if b["voter"] in voters)
    rate=sorted(rates,key=lambda x:(-rates[x],x))[0] if rates else contract["default_payout_bps"]
    cash=int(s.firm_cash[f]);debt=int(s.firm_loan_liabilities_cents[f])+s.firm_interest(f)
    equity=cash+int(s.firm_inventory_basis_cents[f])+int(s.firm_capital_basis_cents[f])+s.input_basis(f)-debt
    n=min(max(0,profit)*rate//10000,max(0,cash-debt),max(0,equity)) if recipients else 0
    expected={}
    for j,h in enumerate(recipients):
        amount=(n//len(recipients))+int(j<n%len(recipients))
        if amount:expected[h]=expected.get(h,0)+amount
    row=dict(kind="organization_distribution",firm_id=s.firm_registry.active_ids[f],slot=f,form=form,authority={"investor":"shareholders","cooperative":"workers","public":"treasury"}[form],
        asset_title="treasury" if form=="public" else "registered_households",eligible=len(voters),votes=sum(rates.values()),payout_bps=rate,earnings_cents=profit,cents=n,
        destination="government" if form=="public" else "household",payments=[dict(id=h,cents=x) for h,x in sorted(expected.items())])
    if row!=event:raise AssertionError("independent organization payout differs")
    if form=="public" and owners or form!="public" and not owners:raise AssertionError("organization title differs from contract")

def settle(s,c,f,contract,profit):
    event=plan(s,c,f,contract,profit);audit_plan(s,c,f,contract,profit,event)
    cash=int(s.firm_cash[f]);gov=int(s.gov_cash);old={p["id"]:int(s.household_cash[p["id"]]) for p in event["payments"]} if event["destination"]=="household" else {}
    for payment in event["payments"]:
        s.transfer("firm",f,event["destination"],payment["id"],payment["cents"],"firm_public_dividend" if event["destination"]=="government" else "dividend")
    if cash-int(s.firm_cash[f])!=event["cents"] or int(s.gov_cash)-gov!=(event["cents"] if event["destination"]=="government" else 0):raise AssertionError("organization settlement cash mismatch")
    if any(int(s.household_cash[p["id"]])-old[p["id"]]!=p["cents"] for p in event["payments"] if event["destination"]=="household"):raise AssertionError("organization member settlement mismatch")
    return event
