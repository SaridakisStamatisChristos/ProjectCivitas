"""Versioned cross-module dependency contract and per-period phase evidence."""
from dataclasses import dataclass
import hashlib,json

@dataclass(frozen=True)
class Phase:
    name:str
    dependencies:tuple[str,...]
    event_key:str

PHASES=(
    Phase("demography",(),"kind"),Phase("migration",("demography",),"status"),
    Phase("social",("migration",),"kind"),Phase("governance",("social",),"kind"),
    Phase("enactment",("governance",),"kind"),Phase("organizations",("enactment",),"kind"),
    Phase("education",("organizations",),"status"),Phase("public_services",("education",),"kind"),
    Phase("technology_release",("public_services",),"kind"),Phase("research",("technology_release",),"kind"),
    Phase("adoption",("research",),"kind"),Phase("economy",("adoption",),"reason"),
    Phase("commit",("economy",),"kind"))

def phase_order(phases=PHASES):
    names=[p.name for p in phases]
    if len(set(names))!=len(names) or any(set(p.dependencies)-set(names) for p in phases):raise ValueError("invalid scheduler dependency identity")
    done=set();out=[]
    while len(out)<len(names):
        ready=[p.name for p in phases if p.name not in done and set(p.dependencies)<=done]
        if not ready:raise ValueError("cyclic scheduler graph")
        for name in ready:done.add(name);out.append(name)
    return tuple(out)

ORDER=phase_order()
CONTRACTS={p.name:p.event_key for p in PHASES}
def enabled(c):return c.world_genesis is not None and c.world_genesis.get("schema_version")==2

def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()

class PhaseTrace:
    def __init__(self,c,step):
        self.active=enabled(c);self.step=step;self.rows=[]
    def record(self,name,enabled,events,*,extra=None):
        if not self.active:return
        if len(self.rows)>=len(ORDER) or ORDER[len(self.rows)]!=name:raise AssertionError("cross-module phase order violated")
        if type(events) is not list or (not enabled and events):raise AssertionError("invalid disabled phase output")
        for e in events:
            if type(e) is not dict or type(e.get(CONTRACTS[name])) is not str:raise AssertionError("invalid typed phase event")
            at=e.get("complete_at") if e.get("kind")=="adoption_finish" else e.get("at_step",self.step)
            if at!=self.step:raise AssertionError("phase event date differs")
        payload=events if extra is None else dict(events=events,**extra)
        self.rows.append(dict(at_step=self.step,phase=name,enabled=bool(enabled),count=len(events),sha256=digest(payload)))
    def core(self,p):
        if not self.active:return
        for e in p.physical_transactions:
            if type(e) is not dict or type(e.get("kind")) is not str:raise AssertionError("invalid physical event contract")
        self.record("economy",True,p.transactions,extra=dict(physical=p.physical_transactions,journal=p.journal,
            financial=p.financial_transactions,bank=p.bank_transactions,fiscal=p.fiscal_transactions,identity=p.firm_identity_transactions,lifecycle=p.lifecycle_transactions,social=p.social_transactions,organizations=p.governance_transactions))
    def finish(self,step):
        if not self.active:return []
        if step!=self.step+1:raise AssertionError("nonconsecutive period commit")
        self.record("commit",True,[])
        if tuple(r["phase"] for r in self.rows)!=ORDER:raise AssertionError("incomplete scheduler cycle")
        return self.rows
