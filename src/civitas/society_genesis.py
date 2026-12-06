"""Coherent version-2 society bundles; deterministic selection without retries."""
from dataclasses import asdict,replace
import numpy as np
from civitas.governance import identifier
from civitas.world_genesis import _obj,_digest,_nonnegative_int,MODES,default_plan

def allowed_fields():
    from civitas.model import Scenario
    return set(Scenario.__dataclass_fields__)-{"world_genesis","name","seed","steps"}

def validate_choice(metadata,scenario):
    if type(metadata) is not dict or set(metadata)!={"id","fields","overrides_sha256"}:raise ValueError("invalid resolved society choice")
    identifier(metadata["id"]);fields=metadata["fields"]
    if type(fields) is not list or any(type(k) is not str or k not in allowed_fields() for k in fields) or fields!=sorted(set(fields)):
        raise ValueError("invalid society override fields")
    values=asdict(scenario)
    if metadata["overrides_sha256"]!=_digest({k:values[k] for k in fields}):raise ValueError("resolved society bundle digest mismatch")

def resolve(plan):
    from civitas.world_genesis import resolve_plan
    d=_obj(plan,"society genesis plan",{"schema_version","mode","seed","base_scenario","scenario_draws","initialization","societies"})
    if type(d.get("schema_version")) is not int or d["schema_version"]!=2 or d.get("mode") not in MODES:raise ValueError("invalid society genesis version/mode")
    seed=_nonnegative_int(d.get("seed"),"plan.seed");mode=d["mode"]
    raw=d.get("societies")
    if type(raw) is not dict or set(raw)!={"selection","fixed_id","alternatives"} or raw["selection"] not in ("fixed","choice") or type(raw["alternatives"]) is not list or not 1<=len(raw["alternatives"])<=32:
        raise ValueError("invalid society bundle selector")
    if mode=="configured" and raw["selection"]!="fixed":raise ValueError("configured society requires fixed bundle")
    if raw["selection"]=="choice" and (raw["fixed_id"] is not None or len(raw["alternatives"])<2):raise ValueError("random selection requires alternatives")
    if raw["selection"]=="fixed":identifier(raw["fixed_id"])
    draws=d.get("scenario_draws",{});initial=d.get("initialization",{})
    stochastic=raw["selection"]=="choice" or any(isinstance(v,dict) and v.get("distribution")!="fixed" for v in [*draws.values(),*initial.values()])
    if mode=="randomized" and not stochastic:raise ValueError("randomized society requires stochastic input")
    seen=set();candidates={}
    for entry in raw["alternatives"]:
        if type(entry) is not dict or set(entry)!={"id","overrides"}:raise ValueError("invalid society bundle")
        ident=identifier(entry["id"])
        if ident in seen:raise ValueError("duplicate society bundle ID")
        seen.add(ident);overrides=_obj(entry["overrides"],"society overrides",allowed_fields())
        if set(overrides)&set(draws):raise ValueError("bundle/scalar draw overlap")
        # Validate all coherent alternatives at the same resolved scalar draw.
        inner=dict(schema_version=1,mode="hybrid" if mode=="randomized" else mode,seed=seed,
                   base_scenario={**d["base_scenario"],**overrides},scenario_draws=draws,initialization=initial)
        c=resolve_plan(inner);fields=sorted(overrides);values=asdict(c)
        metadata=dict(id=ident,fields=fields,overrides_sha256=_digest({k:values[k] for k in fields}))
        c=replace(c,world_genesis=dict(c.world_genesis,schema_version=2,mode=mode,plan_sha256=_digest(plan),society_choice=metadata));c.validate()
        candidates[ident]=c
    if raw["selection"]=="fixed":
        if raw["fixed_id"] not in candidates:raise ValueError("unknown fixed society ID")
        return candidates[raw["fixed_id"]]
    names=sorted(candidates);rng=np.random.default_rng(np.random.SeedSequence([seed,710003]))
    return candidates[names[int(rng.integers(len(names)))]]

def default_society_plan(*,mode="hybrid",seed=42,name="integrated_society",population=10000):
    """Complete small-to-medium integrated synthetic society; not calibrated."""
    if type(population) is not int or not 8<=population<=50000:raise ValueError("default society population must be in [8,50000]; use explicit plan otherwise")
    base=dict(name=name,population=population,household_size=2,steps=24,seed=seed,firms_per_sector=4,market_regions=2,
              initial_household_cash_cents=20000,initial_firm_cash_cents=100000,labor_participation=1.0,
              transaction_trace=True,capital_enabled=True,initial_capital_units_per_firm=20,
              cost_basis_accounting_enabled=True,firm_lifecycle_enabled=True,firm_identity_mode="legal_entity_v1",
              buyer_price_information="two_quotes")
    base["societies"]=dict(version=1,routes={k:[[0,1],[1,0]] for k in ("trade","migration","knowledge")},
                           shocks=[dict(id="trade_embargo",channel="trade",origin=0,destination=1,start=4,end=8,allowed=False)])
    h=(population+1)//2
    base["demography"]=dict(version=1,initial_age_years=30,periods_per_year=12,events=[dict(step=1,kind="birth",household=0),dict(step=3,kind="death",person=1),dict(step=5,kind="formation",person=2,endowment_cents=10)])
    base["geography"]=dict(version=1,capacities=[population+10,population+10],cost_cents_per_person=10,resource_units_per_person=1,moves=[dict(step=3,household=0,destination=1)])
    base["life_course"]=dict(version=1,retirement_age_years=65,needs_bps={},education=dict(capacity=4,tuition_cents=10,skill_gain_bps=2000,sessions=[dict(step=2,person=2,sector="goods")]))
    base["public_services"]=dict(version=1,housing=dict(slots=[h+5,h+5],rent_cents=[5,5]),services=[dict(name="health",sector="services",capacity=[4,4],cost_cents=5,resource_units=1,budget_cents=50)])
    institution=dict(id="assembly",version=1,region=None,open_step=0,close_step=None,minimum_age_years=18,authority=["tax_rate_bps"],submitters=None)
    proposal=dict(id="tax",institution="assembly",proposer=0,submit_step=0,election_step=1,effective_step=2,
        options={"keep":{"kind":"none"},"change":{"kind":"tax_rate_bps","value":2000}},
        voting=dict(method="plurality",seats=None,ballots=[dict(person=i,ranking=["change","keep"]) for i in (0,1,2)]))
    tech=dict(family="process",revision=1,sector="goods",prerequisites=[],capital_min_units=2,skill_floor_bps=5000,productivity_bps=15000,capacity_units=1000,resource_per_unit=1,inputs=[])
    project=dict(id="research",step=0,firm_id=4,technique="process@1",workers=1,wage_cents=20,capital_units=1,resource_units=1,success_bps=10000)
    requests=[dict(id=f"adopt_{firm}",step=2,firm_id=firm,technique="process@1",delay=1,workers=1,wage_cents=10,skill_gain_bps=1000,fee_cents=5,license_cents=0) for firm in (4,5)]
    alternatives=[]
    for ident,form,scope,diffusion in (("open_investor","investor","global","open"),("regional_worker","cooperative","regional","regional")):
        governance=dict(version=1,institutions=[institution],proposals=[proposal],enactment=True,
            organizations=dict(version=1,initial=[dict(firm_id=4,contract=dict(form=form,default_payout_bps=6500,votes=[]))],transitions=[]))
        technology=dict(version=1,techniques=[tech],initially_known=[],releases=[],research=dict(ip="open",projects=[project]),adoption=dict(mode=diffusion,requests=requests),deployment=dict(version=1,sector_entry={}))
        social=dict(version=1,topology="seeded_ring",scope=scope,initial_neighbors=1,max_degree=4,max_edges=population+64,events=[dict(id="new_link",step=2,action="add",a=0,b=population)],sharing="peer_quotes")
        alternatives.append(dict(id=ident,overrides=dict(governance=governance,technology=technology,social=social)))
    initialization=default_plan(mode="hybrid",seed=seed,population=population)["initialization"] if mode!="configured" else {}
    draws={"ownership_fraction":{"distribution":"uniform","low":.05,"high":.2}} if mode=="randomized" else {}
    return dict(schema_version=2,mode=mode,seed=seed,base_scenario=base,scenario_draws=draws,initialization=initialization,
                societies=dict(selection="fixed" if mode=="configured" else "choice",fixed_id="open_investor" if mode=="configured" else None,alternatives=alternatives))
