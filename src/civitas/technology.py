"""Versioned technique registry and exogenous knowledge releases (I1).

Knowledge is not capital, goods, or a productive deployment. I1 only
publishes techniques; the baseline production and automation rules remain
unchanged. Prerequisites refer to exact immutable family/revision keys.
"""
from __future__ import annotations
from dataclasses import dataclass
from copy import deepcopy
import re
from civitas.demography import integer
from civitas.numeric import I64_MAX
from civitas.production_network import ProductionNetwork,Input

MAX_TECHNIQUES=256
MAX_RELEASES=10000

def key(t):
    return f"{t['family']}@{t['revision']}"

def identifier(x):
    if type(x) is not str or re.fullmatch(r"[a-zA-Z0-9_-]{1,48}",x) is None:
        raise ValueError("invalid technology identifier")
    return x

def registry(c):
    return {key(t):t for t in c.technology["techniques"]}

def validate_config(raw,c):
    if type(raw) is not dict or set(raw)-{"research","adoption","deployment"}!={"version","techniques","initially_known","releases"} or type(raw["version"]) is not int or raw["version"]!=1:
        raise ValueError("invalid technology schema")
    techniques=raw["techniques"]
    if type(techniques) is not list or len(techniques)>MAX_TECHNIQUES:raise ValueError("technology registry capacity")
    sectors={s.name:s for s in c.sectors}
    network=ProductionNetwork.from_scenario(c) if c.production_network is not None else None
    catalog=network.catalog if network is not None else None
    capacity={r.output:r.capacity_units*c.firms_per_sector for r in network.recipes} if network is not None else {}
    ids={}
    for t in techniques:
        if type(t) is not dict or set(t)!={"family","revision","sector","prerequisites","capital_min_units","skill_floor_bps","productivity_bps","capacity_units","resource_per_unit","inputs"}:
            raise ValueError("invalid technique")
        identifier(t["family"]);integer(t["revision"],1,2**31-1);name=key(t)
        if name in ids or type(t["sector"]) is not str or t["sector"] not in sectors:raise ValueError("duplicate or unknown technology sector")
        ids[name]=t
        integer(t["capital_min_units"],0,I64_MAX)
        if t["capital_min_units"] and not c.capital_enabled:raise ValueError("capital technique needs capital mode")
        integer(t["skill_floor_bps"],0,1_000_000);integer(t["productivity_bps"],1,100000)
        integer(t["capacity_units"],1,I64_MAX);integer(t["resource_per_unit"],0,I64_MAX)
        if t["resource_per_unit"]>c.resource_capacity or t["resource_per_unit"]*t["capacity_units"]>I64_MAX:raise ValueError("infeasible resource recipe")
        if type(t["prerequisites"]) is not list or len(t["prerequisites"])>MAX_TECHNIQUES or any(type(p) is not str for p in t["prerequisites"]) or len(set(t["prerequisites"]))!=len(t["prerequisites"]):raise ValueError("invalid prerequisites")
        inputs=t["inputs"]
        if type(inputs) is not list or len(inputs)>len(c.sectors) or (inputs and catalog is None):raise ValueError("intermediate recipe requires production network")
        seen=set()
        for row in inputs:
            if type(row) is not dict or set(row)!={"commodity","numerator","denominator"}:raise ValueError("invalid technology coefficient")
            cid=row["commodity"]
            if type(cid) is not str or cid not in capacity or cid in seen or catalog.commodity(cid).kind not in {"intermediate","dual_use"}:raise ValueError("invalid or duplicate technology input")
            seen.add(cid);n=integer(row["numerator"],1,I64_MAX);d=integer(row["denominator"],1,I64_MAX)
            inp=Input(cid,n,d)
            if inp.required(t["capacity_units"])>I64_MAX or inp.required(1)>capacity[cid]:raise ValueError("infeasible technology input requirement")
    for name,t in ids.items():
        if any(p not in ids or p==name for p in t["prerequisites"]):raise ValueError("unknown or self prerequisite")
        for p in t["prerequisites"]:
            other=ids[p]
            if other["family"]==t["family"] and other["revision"]>=t["revision"]:raise ValueError("nonpreceding revision dependency")
    # Kahn elimination avoids recursion on adversarial graphs.
    remaining=set(ids);completed=set()
    while remaining:
        ready={name for name in remaining if set(ids[name]["prerequisites"])<=completed}
        if not ready:raise ValueError("cyclic technology dependency graph")
        completed.update(ready);remaining.difference_update(ready)
    initial=raw["initially_known"]
    if type(initial) is not list or any(type(x) is not str or x not in ids for x in initial) or len(initial)!=len(set(initial)):raise ValueError("invalid initial knowledge")
    known=set(initial)
    if any(not set(ids[x]["prerequisites"])<=known for x in known):raise ValueError("initial knowledge lacks prerequisite")
    releases=raw["releases"]
    if type(releases) is not list or len(releases)>MAX_RELEASES:raise ValueError("release schedule capacity")
    seen=set()
    for r in releases:
        if type(r) is not dict or set(r)!={"id","step","technique"}:raise ValueError("invalid technology release")
        identifier(r["id"]);integer(r["step"],0,2**31-1)
        if r["id"] in seen or type(r["technique"]) is not str or r["technique"] not in ids:raise ValueError("duplicate release or unknown technique")
        seen.add(r["id"])
    if "research" in raw:
        from civitas.research_projects import validate_config as validate_research
        validate_research(raw["research"],c,ids)
    if "adoption" in raw:
        from civitas.adoption import validate_config as validate_adoption
        validate_adoption(raw["adoption"],c,ids)
    if "deployment" in raw:
        from civitas.deployment import validate_config as validate_deployment
        validate_deployment(raw["deployment"],c,ids)

@dataclass
class TechnologyState:
    available:dict
    releases:dict
    research:dict|None=None
    adoption:dict|None=None

    @classmethod
    def initial(cls,c):
        return cls({name:-1 for name in sorted(c.technology["initially_known"])},{},{} if "research" in c.technology else None,{} if "adoption" in c.technology else None)

    @classmethod
    def from_dict(cls,raw):
        if type(raw) is not dict or set(raw)-{"research","adoption"}!={"version","available","releases"} or type(raw["version"]) is not int or raw["version"]!=1 or type(raw["available"]) is not dict or type(raw["releases"]) is not dict:
            raise ValueError("invalid technology checkpoint")
        if "research" in raw and type(raw["research"]) is not dict:raise ValueError("invalid research checkpoint")
        if "adoption" in raw and type(raw["adoption"]) is not dict:raise ValueError("invalid adoption checkpoint")
        return cls(deepcopy(raw["available"]),deepcopy(raw["releases"]),deepcopy(raw.get("research")),deepcopy(raw.get("adoption")))

    def to_dict(self):
        out=dict(version=1,available=deepcopy(self.available),releases=deepcopy(self.releases))
        if self.research is not None:out["research"]=deepcopy(self.research)
        if self.adoption is not None:out["adoption"]=deepcopy(self.adoption)
        return out

    def validate(self,s,c):
        if ("research" in c.technology)!=(self.research is not None):raise ValueError("research mode mismatch")
        known,records=replay(c,s.step,self.research,s)
        if self.available!=known or self.releases!=records:raise ValueError("technology availability differs from authorized release history")
        if ("adoption" in c.technology)!=(self.adoption is not None):raise ValueError("adoption mode mismatch")
        if self.adoption is not None:
            from civitas.adoption import validate_state
            validate_state(s,c)

def replay(c,end,research=None,s=None,skip_current_research=False):
    """Independent history reconstruction: one opening knowledge snapshot per date."""
    ids=registry(c);known={name:-1 for name in c.technology["initially_known"]};records={}
    dates={}
    for r in c.technology["releases"]:
        if r["step"]<end:dates.setdefault(r["step"],[]).append(r)
    projects={}
    if research is not None:
        for p in c.technology["research"]["projects"]:
            if p["step"]<end and not (skip_current_research and p["step"]==end-1):projects.setdefault(p["step"],[]).append(p)
        due={p["id"] for rows in projects.values() for p in rows}
        if set(research)!=due:raise ValueError("research history incomplete or premature")
    for step in sorted(set(dates)|set(projects)):
        rows=dates.get(step,[])
        opening=set(known)
        for r in sorted(rows,key=lambda a:a["id"]):
            name=r["technique"]
            status="already_known" if name in known else "prerequisite" if any(p not in opening for p in ids[name]["prerequisites"]) else "released"
            if status=="released":known[name]=step
            records[r["id"]]=dict(technique=name,at_step=step,status=status)
        used=set()
        for p in sorted(projects.get(step,[]),key=lambda p:p["id"]):
            from civitas.research_projects import validate_record
            r=research[p["id"]]
            validate_record(c,p,r,known,s)
            if r["status"] in ("success","failure"):
                if not set(ids[p["technique"]]["prerequisites"])<=opening or used.intersection(r["workers"]):raise ValueError("research prerequisite or labor conflict")
                used.update(r["workers"])
            if r["status"]=="success":known[p["technique"]]=step
    return known,records

def advance(s,c):
    tech=s.technology;opening=set(tech.available);events=[];ids=registry(c)
    for r in sorted(c.technology["releases"],key=lambda a:a["id"]):
        if r["step"]!=s.step:continue
        name=r["technique"]
        if name in tech.available:status="already_known"
        elif not set(ids[name]["prerequisites"])<=opening:status="prerequisite"
        else:status="released";tech.available[name]=s.step
        record=dict(technique=name,at_step=s.step,status=status)
        tech.releases[r["id"]]=record;events.append(dict(kind="technology_release",release=r["id"],**record))
    return events

def audit(before,after,events,c):
    known,records=replay(c,before.step+1,before.technology.research,before,skip_current_research=True)
    expected=[dict(kind="technology_release",release=i,**v) for i,v in sorted(records.items()) if v["at_step"]==before.step]
    if events!=expected or after.technology.available!=known or after.technology.releases!=records:
        raise AssertionError("technology release replay mismatch")
    if before.total_money()!=after.total_money() or before.resource!=after.resource or before.firm_capital.tolist()!=after.firm_capital.tolist() or before.inventory.tolist()!=after.inventory.tolist():
        raise AssertionError("knowledge release created or consumed real assets")

def compatibility(s,c,firm,technique):
    """Bounded adoption eligibility, not permission to bypass procurement."""
    if type(firm) is not int or not 0<=firm<len(s.firm_cash) or technique not in registry(c):raise ValueError("unknown firm or technique")
    t=registry(c)[technique]
    if not s.firm_active[firm]:return "inactive"
    if technique not in s.technology.available:return "unavailable"
    if c.sectors[firm//c.firms_per_sector].name!=t["sector"]:return "sector"
    if s.firm_capital[firm]<t["capital_min_units"]:return "capital"
    sec=firm//c.firms_per_sector
    if not any(float(s.skills[p,sec])*10000>=t["skill_floor_bps"] for p in range(len(s.participation)) if s.participation[p]):return "skill"
    return "compatible"
