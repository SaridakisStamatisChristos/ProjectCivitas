"""Deterministic synthetic voting; ballots are configured rankings, never real profiles."""
from collections import Counter
from civitas.demography import integer

METHODS={"plurality","runoff","proportional"}

def validate(v,options):
    if type(v) is not dict or set(v)!={"method","ballots","seats"} or type(v["method"]) is not str or v["method"] not in METHODS:
        raise ValueError("invalid voting configuration")
    if v["method"]=="proportional":integer(v["seats"],1,10000)
    elif v["seats"] is not None:raise ValueError("seats only apply to proportional voting")
    ballots=v["ballots"]
    if type(ballots) is not list or len(ballots)>1000000:raise ValueError("invalid ballots")
    seen=set()
    for b in ballots:
        if type(b) is not dict or set(b)!={"person","ranking"}:raise ValueError("invalid ballot")
        p=integer(b["person"],0,999999)
        if p in seen:raise ValueError("duplicate ballot")
        seen.add(p)
        r=b["ranking"]
        if type(r) is not list or any(type(x) is not str or x not in options for x in r) or len(set(r))!=len(r):
            raise ValueError("invalid ballot ranking")

def tally(v,options,eligible_count,accepted):
    """Accepted nonempty rankings only; exact integer largest-remainder seats."""
    names=sorted(options)
    by_person={b["person"]:b["ranking"] for b in v["ballots"]}
    rankings=[by_person[p] for p in accepted]
    n=len(rankings);counts=Counter(r[0] for r in rankings)
    first={k:counts[k] for k in names}
    ordered=sorted(names,key=lambda k:(-first[k],k))
    result=dict(method=v["method"],eligible=eligible_count,turnout=n,abstentions=eligible_count-n,
                first=first,runoff=None,seats=None,winner=None)
    if n==0:
        if v["method"]=="proportional":result["seats"]={k:0 for k in names}
        return result
    top=ordered[0]
    if v["method"]=="plurality" or (v["method"]=="runoff" and first[top]*2>n):
        result["winner"]=top
    elif v["method"]=="runoff":
        finalists=set(ordered[:2]);votes={k:0 for k in sorted(finalists)}
        for r in rankings:
            chosen=next((k for k in r if k in finalists),None)
            if chosen is not None:votes[chosen]+=1
        result["runoff"]=votes
        if sum(votes.values()):result["winner"]=min(votes,key=lambda k:(-votes[k],k))
    else:
        seats=v["seats"];allocated={k:first[k]*seats//n for k in names}
        remaining=seats-sum(allocated.values())
        for k in sorted(names,key=lambda k:(-(first[k]*seats%n),k))[:remaining]:allocated[k]+=1
        result["seats"]=allocated
        result["winner"]=next((k for k in names if allocated[k]*2>seats),None)
    return result

def decide(p,eligible):
    living=set(eligible);v=p["voting"]
    accepted=sorted(b["person"] for b in v["ballots"] if b["person"] in living and b["ranking"])
    return tally(v,p["options"],len(living),accepted),accepted

def independent(p,eligible):
    """Separate arithmetic/selection implementation for period-event replay."""
    v=p["voting"];names=sorted(p["options"]);electors=set(eligible)
    pairs=sorted((b["person"],b["ranking"]) for b in v["ballots"] if b["person"] in electors and b["ranking"])
    counts={k:sum(r[0]==k for _,r in pairs) for k in names}
    total=sum(counts.values());winner=None;runoff=None;seats=None
    order=sorted(names,key=lambda k:(-counts[k],k))
    method=v["method"]
    if method=="proportional":
        seats={k:0 for k in names}
        if total:
            remainders={}
            for k in names:seats[k],remainders[k]=divmod(counts[k]*v["seats"],total)
            for _ in range(v["seats"]-sum(seats.values())):
                k=min(remainders,key=lambda k:(-remainders[k],k));seats[k]+=1;del remainders[k]
            for k in names:
                if 2*seats[k]>v["seats"]:winner=k
    elif total:
        if method=="plurality" or 2*counts[order[0]]>total:winner=order[0]
        else:
            a,b=order[:2];runoff={a:0,b:0}
            for _,r in pairs:
                ia=r.index(a) if a in r else len(r);ib=r.index(b) if b in r else len(r)
                if ia<ib:runoff[a]+=1
                elif ib<ia:runoff[b]+=1
            if runoff[a]+runoff[b]:winner=sorted(runoff,key=lambda k:(-runoff[k],k))[0]
    return dict(method=method,eligible=len(electors),turnout=total,abstentions=len(electors)-total,first=counts,
                runoff=runoff,seats=seats,winner=winner),[person for person,_ in pairs]

def validate_record(p,r,s):
    data=r["election"]
    accepted=r["accepted_ballots"]
    if type(data) is not dict or type(accepted) is not list:raise ValueError("invalid election checkpoint")
    for x in accepted:integer(x,0,len(s.demography.birth_steps)-1)
    if accepted!=sorted(set(accepted)):raise ValueError("duplicate election ballot identity")
    eligible=integer(data.get("eligible"),len(accepted),len(s.demography.birth_steps))
    allowed={b["person"] for b in p["voting"]["ballots"] if b["ranking"]}
    if not set(accepted)<=allowed:raise ValueError("unknown accepted ballot")
    if data!=tally(p["voting"],p["options"],eligible,accepted):raise ValueError("election tally mismatch")
    if r["status"]!=("decided" if data["winner"] is not None else "no_decision") or r["reason"] is not None:
        raise ValueError("invalid election decision state")
