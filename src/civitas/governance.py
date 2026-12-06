"""Versioned synthetic institutional charters and bounded policy authority.

Only the enumerated policy instruments can be authorized. Neither money
creation nor changes to accounting, ownership titles or physical invariants
are policy instruments. IDs are local, synthetic and immutable.
"""
from dataclasses import dataclass,asdict
from copy import deepcopy
import re
from civitas.demography import integer

GLOBAL={"tax_rate_bps","redistribution_bps","transfer_recipient_bps","transfer_budget_cents","service_budget_cents"}
AUTHORITY=GLOBAL|{"project"}
MAX_PROPOSALS=10000

def identifier(x):
    if type(x) is not str or re.fullmatch(r"[a-zA-Z0-9_-]{1,64}",x) is None:
        raise ValueError("invalid institutional identifier")
    return x

def validate_action(action,c):
    if type(action) is not dict or action.get("kind") not in AUTHORITY|{"none"}:
        raise ValueError("unknown or immutable policy instrument")
    kind=action["kind"]
    if kind=="none":
        if set(action)!={"kind"}:raise ValueError("invalid no-change option")
    elif kind in {"tax_rate_bps","redistribution_bps","transfer_recipient_bps"}:
        if set(action)!={"kind","value"}:raise ValueError("invalid rate action")
        integer(action["value"],1 if kind=="transfer_recipient_bps" and c.fiscal is not None else 0,10000)
    elif kind=="transfer_budget_cents":
        if set(action)!={"kind","value"} or c.fiscal is None:raise ValueError("transfer budget requires fiscal module")
        integer(action["value"])
        if action["value"] and not c.fiscal["recipient_fraction_bps"]:raise ValueError("transfer requires eligible fraction")
    elif kind=="service_budget_cents":
        if set(action)!={"kind","service","value"} or c.public_services is None or action["service"] not in {x["name"] for x in c.public_services.get("services",[])}:
            raise ValueError("unknown service appropriation")
        integer(action["value"])
    else:
        if set(action)!={"kind","region","sector","cents","resource_units","units"}:
            raise ValueError("invalid public project")
        integer(action["region"],0,c.market_regions-1)
        if action["sector"] not in {x.name for x in c.sectors}:raise ValueError("unknown project supplier sector")
        for key in ("cents","resource_units","units"):integer(action[key],1)

def validate_config(raw,c):
    if c.demography is None:raise ValueError("governance requires demography")
    if type(raw) is not dict or set(raw)-{"enactment","organizations"}!={"version","institutions","proposals"} or type(raw["version"]) is not int or raw["version"]!=1 or type(raw.get("enactment",False)) is not bool:
        raise ValueError("invalid governance schema")
    if "organizations" in raw:
        from civitas.organizations import validate_config as validate_org
        validate_org(raw["organizations"],c)
    bodies=raw["institutions"];proposals=raw["proposals"]
    if type(bodies) is not list or len(bodies)>100 or type(proposals) is not list or len(proposals)>MAX_PROPOSALS:
        raise ValueError("institution or proposal capacity exceeded")
    by_id={}
    for b in bodies:
        if type(b) is not dict or set(b)!={"id","version","region","open_step","close_step","minimum_age_years","authority","submitters"}:
            raise ValueError("invalid institutional charter")
        i=identifier(b["id"])
        if i in by_id or type(b["version"]) is not int or b["version"]!=1:raise ValueError("duplicate or unsupported charter")
        by_id[i]=b
        if b["region"] is not None:integer(b["region"],0,c.market_regions-1)
        integer(b["open_step"],0,2**31-1)
        if b["close_step"] is not None:integer(b["close_step"],b["open_step"]+1,2**31-1)
        integer(b["minimum_age_years"],0,150)
        a=b["authority"]
        if type(a) is not list or any(type(x) is not str or x not in AUTHORITY for x in a) or len(a)!=len(set(a)):
            raise ValueError("invalid charter authority")
        if b["region"] is not None and set(a)&GLOBAL:raise ValueError("regional institutions cannot set global policy")
        if b["submitters"] is not None:
            if type(b["submitters"]) is not list or len(b["submitters"])>1_000_000:raise ValueError("invalid submitter list")
            for p in b["submitters"]:integer(p,0,999999)
            if len(set(b["submitters"]))!=len(b["submitters"]):raise ValueError("duplicate submitter")
    ids=set()
    for p in proposals:
        if type(p) is not dict or set(p)-{"voting"}!={"id","institution","proposer","submit_step","election_step","effective_step","options"}:
            raise ValueError("invalid proposal schema")
        i=identifier(p["id"])
        if i in ids or identifier(p["institution"]) not in by_id:raise ValueError("duplicate proposal or unknown institution")
        ids.add(i);integer(p["proposer"],0,999999)
        integer(p["submit_step"],0,2**31-3);integer(p["election_step"],p["submit_step"]+1,2**31-2)
        integer(p["effective_step"],p["election_step"]+1,2**31-1)
        options=p["options"]
        if type(options) is not dict or not 2<=len(options)<=20:raise ValueError("proposal needs 2–20 options")
        for k,a in options.items():identifier(k);validate_action(a,c)
        if "voting" in p:
            from civitas.elections import validate
            validate(p["voting"],options)

def is_open(b,step):
    return b["open_step"]<=step and (b["close_step"] is None or step<b["close_step"])

def members(s,c,b):
    if not is_open(b,s.step):return []
    py=c.demography.get("periods_per_year",12)
    return [i for i,birth in enumerate(s.demography.birth_steps)
            if s.demography.death_steps[i] is None
            and (s.step-birth)//py>=b["minimum_age_years"]
            and (b["region"] is None or s.demography.regions[int(s.household_of_agent[i])]==b["region"])]

def authorization(s,c,b,p):
    if not is_open(b,s.step):return "institution_closed"
    if p["proposer"] not in members(s,c,b):return "not_member"
    if b["submitters"] is not None and p["proposer"] not in b["submitters"]:return "no_submission_right"
    for a in p["options"].values():
        if a["kind"]=="none":continue
        if a["kind"] not in b["authority"]:return "outside_authority"
        if a["kind"]=="project" and b["region"] is not None and a["region"]!=b["region"]:return "outside_jurisdiction"
    return None

@dataclass
class GovernanceState:
    records:dict
    organization_transitions:dict|None=None
    @classmethod
    def empty(cls,organizations=False):return cls({},{} if organizations else None)
    def to_dict(self):
        data=deepcopy(asdict(self))
        if self.organization_transitions is None:del data["organization_transitions"]
        return data
    @classmethod
    def from_dict(cls,raw):
        if type(raw) is not dict or set(raw)-{"organization_transitions"}!={"records"} or type(raw["records"]) is not dict or ("organization_transitions" in raw and type(raw["organization_transitions"]) is not dict):
            raise ValueError("invalid governance checkpoint")
        return cls(deepcopy(raw["records"]),deepcopy(raw.get("organization_transitions")))
    def validate(self,s,c):
        if type(self.records) is not dict:raise ValueError("invalid proposal records")
        from civitas.organizations import enabled,validate_state
        if enabled(c)!=(self.organization_transitions is not None):raise ValueError("organization checkpoint mode mismatch")
        if enabled(c):validate_state(s,c,self.organization_transitions)
        proposals={p["id"]:p for p in c.governance["proposals"] if p["submit_step"]<s.step}
        if set(self.records)!=set(proposals):raise ValueError("proposal lifecycle mismatch")
        for i,r in self.records.items():
            p=proposals[i]
            election_due="voting" in p and p["election_step"]<s.step and r.get("status")!="rejected" if type(r) is dict else False
            fields={"status","reason","submitted_step","election_step","effective_step"}
            if election_due:fields|={"election","accepted_ballots"}
            enactment_due=election_due and c.governance.get("enactment",False) and r.get("status")=="decided" and p["effective_step"]<s.step
            if enactment_due:fields.add("enactment")
            if type(r) is not dict or set(r)!=fields:
                raise ValueError("invalid proposal record")
            if (r["submitted_step"],r["election_step"],r["effective_step"])!=(p["submit_step"],p["election_step"],p["effective_step"]):
                raise ValueError("proposal dates differ from charter schedule")
            if election_due:
                from civitas.elections import validate_record
                validate_record(p,r,s)
                if enactment_due:
                    from civitas.policy import validate_record as validate_enactment
                    validate_enactment(p,r,s,c)
                continue
            if r["status"]=="pending" and r["reason"] is None:continue
            if r["status"]!="rejected" or r["reason"] not in {"institution_closed","not_member","no_submission_right","outside_authority","outside_jurisdiction"}:
                raise ValueError("invalid proposal authorization state")

def advance(s,c):
    events=[]
    bodies={b["id"]:b for b in c.governance["institutions"]}
    for i,b in sorted(bodies.items()):
        if s.step in (b["open_step"],b["close_step"]):
            events.append(dict(kind="institution",institution=i,status="opened" if s.step==b["open_step"] else "closed",at_step=s.step))
    for p in sorted(c.governance["proposals"],key=lambda p:p["id"]):
        if p["submit_step"]!=s.step:continue
        b=bodies[p["institution"]];reason=authorization(s,c,b,p)
        r=dict(status="pending" if reason is None else "rejected",reason=reason,submitted_step=s.step,election_step=p["election_step"],effective_step=p["effective_step"])
        s.governance.records[p["id"]]=r
        events.append(dict(kind="proposal",proposal=p["id"],institution=b["id"],proposer=p["proposer"],**r))
    from civitas.elections import decide
    for p in sorted(c.governance["proposals"],key=lambda p:p["id"]):
        if "voting" not in p or p["election_step"]!=s.step:continue
        r=s.governance.records[p["id"]]
        if r["status"]!="pending":continue
        outcome,accepted=decide(p,members(s,c,bodies[p["institution"]]))
        r.update(status="decided" if outcome["winner"] is not None else "no_decision",election=outcome,accepted_ballots=accepted)
        events.append(dict(kind="election",proposal=p["id"],institution=p["institution"],at_step=s.step,**outcome))
    return events

def audit(before,after,events,c):
    """Independently reconstruct current charter rights and expected submissions."""
    step=before.step;expected=[];records=deepcopy(before.governance.records)
    bodies={b["id"]:b for b in c.governance["institutions"]}
    for i,b in sorted(bodies.items()):
        for event,date in (("opened",b["open_step"]),("closed",b["close_step"])):
            if date==step:expected.append(dict(kind="institution",institution=i,status=event,at_step=step))
    for p in sorted(c.governance["proposals"],key=lambda x:x["id"]):
        if p["submit_step"]!=step:continue
        b=bodies[p["institution"]];person=p["proposer"];d=before.demography
        closed=step<b["open_step"] or b["close_step"] is not None and step>=b["close_step"]
        eligible=(person<len(d.birth_steps) and d.death_steps[person] is None and (step-d.birth_steps[person])>=b["minimum_age_years"]*c.demography.get("periods_per_year",12)
                  and (b["region"] is None or d.regions[int(before.household_of_agent[person])]==b["region"]))
        acts=[a for a in p["options"].values() if a["kind"]!="none"]
        reason=("institution_closed" if closed else "not_member" if not eligible else
                "no_submission_right" if b["submitters"] is not None and person not in b["submitters"] else
                "outside_authority" if any(a["kind"] not in b["authority"] for a in acts) else
                "outside_jurisdiction" if any(a["kind"]=="project" and b["region"] is not None and a["region"]!=b["region"] for a in acts) else None)
        r=dict(status="rejected" if reason else "pending",reason=reason,submitted_step=step,election_step=p["election_step"],effective_step=p["effective_step"])
        records[p["id"]]=r;expected.append(dict(kind="proposal",proposal=p["id"],institution=b["id"],proposer=person,**r))
    from civitas.elections import independent
    for p in sorted(c.governance["proposals"],key=lambda p:p["id"]):
        if "voting" not in p or p["election_step"]!=step:continue
        r=records[p["id"]]
        if r["status"]!="pending":continue
        b=bodies[p["institution"]];d=before.demography
        eligible=[i for i,birth in enumerate(d.birth_steps) if d.death_steps[i] is None and b["open_step"]<=step and (b["close_step"] is None or step<b["close_step"]) and step-birth>=b["minimum_age_years"]*c.demography.get("periods_per_year",12) and (b["region"] is None or d.regions[int(before.household_of_agent[i])]==b["region"])]
        outcome,accepted=independent(p,eligible)
        r.update(status="decided" if outcome["winner"] is not None else "no_decision",election=outcome,accepted_ballots=accepted)
        expected.append(dict(kind="election",proposal=p["id"],institution=p["institution"],at_step=step,**outcome))
    if events!=expected or records!=after.governance.records or before.total_money()!=after.total_money() or before.resource!=after.resource:
        raise AssertionError("independent institutional authorization replay mismatch")
