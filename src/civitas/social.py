"""Bounded sparse social links over append-only demographic person identities."""
from dataclasses import dataclass
from collections import Counter,defaultdict
from copy import deepcopy
import numpy as np
from civitas.demography import integer
from civitas.governance import identifier

MAX_EDGES=100000
MAX_EVENTS=50000

def validate_config(raw,c):
    if c.demography is None:raise ValueError("social graph requires stable demographic identities")
    fields={"version","topology","scope","initial_neighbors","max_degree","max_edges","events","sharing"}
    if type(raw) is not dict or set(raw)!=fields or type(raw["version"]) is not int or raw["version"]!=1:raise ValueError("invalid social schema")
    if type(raw["topology"]) is not str or raw["topology"] not in {"empty","ring","seeded_ring"} or raw["scope"] not in ("global","regional") or raw["sharing"] not in ("none","peer_quotes"):raise ValueError("unknown social rule")
    degree=integer(raw["max_degree"],1,32);edges=integer(raw["max_edges"],0,MAX_EDGES);neighbors=integer(raw["initial_neighbors"],0,16)
    if 2*neighbors>degree or c.population*neighbors>edges or (raw["topology"]=="empty" and neighbors):raise ValueError("initial topology exceeds graph bounds")
    if raw["sharing"]=="peer_quotes" and (c.buyer_price_information!="two_quotes" or c.firm_reentry_enabled and c.firm_identity_mode!="legal_entity_v1"):raise ValueError("peer quotes require two-quote mode and stable reusable firm titles")
    if type(raw["events"]) is not list or len(raw["events"])>MAX_EVENTS:raise ValueError("social schedule capacity")
    seen=set()
    for e in raw["events"]:
        if type(e) is not dict or set(e)!={"id","step","action","a","b"} or e["action"] not in ("add","remove"):raise ValueError("invalid social event")
        i=identifier(e["id"])
        if i in seen:raise ValueError("duplicate social event")
        seen.add(i);integer(e["step"],0,2**31-1);a=integer(e["a"],0,999999);b=integer(e["b"],0,999999)
        if a>=b:raise ValueError("social edge must be canonical, non-self")

def initial_edges(c):
    raw=c.social;groups=defaultdict(list)
    h=(c.population+c.household_size-1)//c.household_size
    regions=np.arange(h,dtype=np.int64)%c.market_regions
    if c.household_region_assignment=="balanced_shuffle" and c.market_regions>1:
        np.random.default_rng(np.random.SeedSequence([c.seed,c.region_assignment_seed,20261113])).shuffle(regions)
    if c.geography is not None and "initial_regions" in c.geography:regions=c.geography["initial_regions"]
    for p in range(c.population):groups[int(regions[p//c.household_size]) if raw["scope"]=="regional" else 0].append(p)
    rng=np.random.default_rng(np.random.SeedSequence([c.seed,20261206,701]))
    edges=set()
    for _,people in sorted(groups.items()):
        if raw["topology"]=="seeded_ring":people=list(map(int,rng.permutation(people)))
        for i,p in enumerate(people):
            for d in range(1,min(raw["initial_neighbors"],len(people)-1)+1):
                q=people[(i+d)%len(people)];edges.add(tuple(sorted((p,q))))
    return sorted(edges)

def living(s,p,step=None):
    if not 0<=p<len(s.demography.birth_steps):return False
    if step is None:return s.demography.death_steps[p] is None
    d=s.demography.death_steps[p]
    return s.demography.birth_steps[p]<=step and (d is None or d>step)

def region(s,p):return s.demography.regions[int(s.household_of_agent[p])]

def prune_reason(s,c,a,b):
    if not living(s,a) or not living(s,b):return "death"
    if c.social["scope"]=="regional" and region(s,a)!=region(s,b):return "migration"
    return None

def row(step,kind,id,action,a,b,status,reason=None):
    return dict(at_step=step,kind=kind,id=id,action=action,a=a,b=b,status=status,reason=reason)

@dataclass
class SocialState:
    edges:list
    history:list

    @classmethod
    def initial(cls,c):return cls([list(e) for e in initial_edges(c)],[])
    def to_dict(self):return dict(version=1,edges=deepcopy(self.edges),history=deepcopy(self.history))
    @classmethod
    def from_dict(cls,raw):
        if type(raw) is not dict or set(raw)!={"version","edges","history"} or type(raw["version"]) is not int or raw["version"]!=1 or type(raw["edges"]) is not list or type(raw["history"]) is not list:raise ValueError("invalid social checkpoint")
        return cls(deepcopy(raw["edges"]),deepcopy(raw["history"]))

    def validate(self,s,c):
        cfg=c.social
        if type(self.edges) is not list or len(self.edges)>cfg["max_edges"] or type(self.history) is not list or len(self.history)>cfg["max_edges"]+2*len(cfg["events"]):raise ValueError("social checkpoint bound")
        graph=set(initial_edges(c));degree=Counter(p for edge in graph for p in edge)
        scheduled={e["id"]:e for e in cfg["events"] if e["step"]<s.step};seen=set();previous=(-1,-1,"")
        for r in self.history:
            fields={"at_step","kind","id","action","a","b","status","reason"}
            if type(r) is not dict or set(r)!=fields:raise ValueError("invalid graph history")
            step=integer(r["at_step"],0,s.step-1);a=integer(r["a"],0,999999);b=integer(r["b"],0,999999)
            if a>=b:raise ValueError("invalid graph endpoint order")
            edge=(a,b);kind=r["kind"]
            if kind=="social_prune":
                k=(step,0,f"{a:07d}:{b:07d}")
                if r["id"] is not None or r["action"]!="remove" or r["status"]!="removed" or edge not in graph or r["reason"] not in ("death","migration"):raise ValueError("invalid graph prune")
                if r["reason"]=="death" and living(s,a,step) and living(s,b,step):raise ValueError("pruned living endpoints as dead")
                if r["reason"]=="migration" and cfg["scope"]!="regional":raise ValueError("global graph migration prune")
            elif kind=="social_link":
                i=r["id"]
                if type(i) is not str or i not in scheduled or i in seen:raise ValueError("unknown or duplicate link event")
                e=scheduled[i];seen.add(i);k=(step,1,i)
                if (e["step"],e["action"],e["a"],e["b"])!=(step,r["action"],a,b):raise ValueError("link history differs from schedule")
                if e["action"]=="remove":
                    expected="removed" if edge in graph else "denied"
                    if r["status"]!=expected or r["reason"]!=(None if edge in graph else "missing"):raise ValueError("invalid link removal")
                else:
                    reason="endpoint" if not living(s,a,step) or not living(s,b,step) else "existing" if edge in graph else "degree" if degree[a]>=cfg["max_degree"] or degree[b]>=cfg["max_degree"] else "capacity" if len(graph)>=cfg["max_edges"] else None
                    if reason is None and r["reason"]=="regional" and cfg["scope"]=="regional":reason="regional"
                    if r["status"]!=("added" if reason is None else "denied") or r["reason"]!=reason:raise ValueError("invalid link addition")
            else:raise ValueError("invalid graph event kind")
            if k<=previous:raise ValueError("graph history order")
            previous=k
            if r["status"]=="removed":graph.remove(edge);degree[a]-=1;degree[b]-=1
            elif r["status"]=="added":graph.add(edge);degree[a]+=1;degree[b]+=1
        if seen!=set(scheduled):raise ValueError("missing scheduled social events")
        if self.edges!=[list(e) for e in sorted(graph)]:raise ValueError("graph differs from replay")
        if any(prune_reason(s,c,*edge) is not None for edge in graph):raise ValueError("dangling or region-ineligible social edge")
        if len(graph)>cfg["max_edges"] or any(n>cfg["max_degree"] for n in degree.values()):raise ValueError("graph bound exceeded")

def advance(s,c):
    cfg=c.social;graph={tuple(e) for e in s.social.edges};degree=Counter(p for e in graph for p in e);events=[]
    for a,b in sorted(graph):
        reason=prune_reason(s,c,a,b)
        if reason:
            graph.remove((a,b));degree[a]-=1;degree[b]-=1
            events.append(row(s.step,"social_prune",None,"remove",a,b,"removed",reason))
    for e in sorted(cfg["events"],key=lambda x:x["id"]):
        if e["step"]!=s.step:continue
        a,b=e["a"],e["b"];edge=(a,b);reason=None
        if e["action"]=="remove":
            if edge not in graph:reason="missing"
            else:graph.remove(edge);degree[a]-=1;degree[b]-=1
            status="removed" if reason is None else "denied"
        else:
            if not living(s,a) or not living(s,b):reason="endpoint"
            elif edge in graph:reason="existing"
            elif degree[a]>=cfg["max_degree"] or degree[b]>=cfg["max_degree"]:reason="degree"
            elif len(graph)>=cfg["max_edges"]:reason="capacity"
            elif cfg["scope"]=="regional" and region(s,a)!=region(s,b):reason="regional"
            else:graph.add(edge);degree[a]+=1;degree[b]+=1
            status="added" if reason is None else "denied"
        events.append(row(s.step,"social_link",e["id"],e["action"],a,b,status,reason))
    s.social.edges=[list(e) for e in sorted(graph)];s.social.history.extend(deepcopy(events))
    return events

def audit(before,after,events,c):
    cfg=c.social;adj=defaultdict(set);expected=[]
    for a,b in before.social.edges:
        if before.demography.death_steps[a] is not None or before.demography.death_steps[b] is not None:reason="death"
        elif cfg["scope"]=="regional" and before.demography.regions[int(before.household_of_agent[a])]!=before.demography.regions[int(before.household_of_agent[b])]:reason="migration"
        else:reason=None
        if reason:expected.append(row(before.step,"social_prune",None,"remove",a,b,"removed",reason))
        else:adj[a].add(b);adj[b].add(a)
    count=sum(map(len,adj.values()))//2
    for e in sorted((e for e in cfg["events"] if e["step"]==before.step),key=lambda e:e["id"]):
        a,b=e["a"],e["b"];reason=None
        if e["action"]=="remove":
            if b not in adj[a]:reason="missing"
            else:adj[a].remove(b);adj[b].remove(a);count-=1
            status="denied" if reason else "removed"
        else:
            checks=[(b>=len(before.demography.death_steps) or not living(before,a) or not living(before,b),"endpoint"),(b in adj[a],"existing"),(len(adj[a])>=cfg["max_degree"] or len(adj[b])>=cfg["max_degree"],"degree"),(count>=cfg["max_edges"],"capacity")]
            reason=next((v for failed,v in checks if failed),None)
            if reason is None and cfg["scope"]=="regional" and region(before,a)!=region(before,b):reason="regional"
            if reason is None:adj[a].add(b);adj[b].add(a);count+=1
            status="denied" if reason else "added"
        expected.append(row(before.step,"social_link",e["id"],e["action"],a,b,status,reason))
    graph=[list(e) for e in sorted((a,b) for a,peers in adj.items() for b in peers if a<b)]
    if graph!=after.social.edges or events!=expected or after.social.history!=before.social.history+expected or before.demography!=after.demography or before.total_money()!=after.total_money() or before.resource!=after.resource or not np.array_equal(before.skills,after.skills):raise AssertionError("independent graph replay mismatch")

def referrals(s,c):
    """Previous-period employment provides one deterministic peer seller referral.

    Referrals reveal a seller identity, never an invented historical quote.
    Actual price and stock are still read from the current market.
    """
    if s.social is None or c.social["sharing"]=="none" or s.step==0:return {}
    result={}
    for a,b in s.social.edges:
        for recipient,source in ((a,b),(b,a)):
            h=int(s.household_of_agent[recipient]);f=int(s.last_employment[source])
            if h==int(s.household_of_agent[source]) or f<0 or not s.firm_active[f]:continue
            if s.firm_registry is not None and s.firm_registry.id_at_period(f,s.step)!=s.firm_registry.active_ids[f]:continue
            if c.restrict_household_sales and region(s,recipient)!=(f%c.firms_per_sector)%c.market_regions:continue
            k=f//c.firms_per_sector;candidate=(recipient,source,f)
            if (h,k) not in result or candidate<result[h,k]:result[h,k]=candidate
    return result

def audit_referrals(s,c,offers):
    expected={}
    if c.social["sharing"]=="peer_quotes" and s.step:
        for edge in s.social.edges:
            for a,b in (edge,edge[::-1]):
                h=int(s.household_of_agent[a]);f=int(s.last_employment[b])
                if int(s.household_of_agent[b])==h or f<0 or not s.firm_active[f]:continue
                if s.firm_registry is not None:
                    legal=s.firm_registry.active_ids[f]
                    if legal is None or not s.firm_registry.records[legal].opened_step<s.step:continue
                if c.restrict_household_sales and (f%c.firms_per_sector)%c.market_regions!=s.demography.regions[h]:continue
                key=(h,f//c.firms_per_sector);v=(a,b,f)
                expected[key]=min(expected.get(key,v),v)
    if offers!=expected:raise AssertionError("peer referral identity or scope mismatch")

def metrics(s,c):
    degree=Counter(p for e in s.social.edges for p in e);n=int(s.demography.alive().sum())
    return dict(social_edges=len(s.social.edges),social_mean_degree=2*len(s.social.edges)/n if n else None,social_isolates=n-len(degree))
