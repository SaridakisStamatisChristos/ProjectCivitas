"""Independent replay of population membership and estate monetary transfers."""
from copy import deepcopy
import numpy as np

def audit(before,after,events,c):
    old=before.demography
    births=list(old.birth_steps);deaths=list(old.death_steps);prefs=list(old.labor_preferences);heirs=list(old.heirs);regions=list(old.regions)
    members=list(map(int,before.household_of_agent));cash=list(map(int,before.household_cash));savings=list(map(int,before.household_savings))
    principal=list(map(int,before.household_loan_assets_cents));gov=before.gov_cash
    schedule=c.demography.get("events",[])[old.cursor:after.demography.cursor];i=0;pending_endowment=None
    def check(ok,msg):
        if not ok:raise AssertionError(msg)
    for e in events:
        kind=e["kind"]
        if pending_endowment is not None:
            check(kind=="cash" and e["reason"]=="household_endowment","missing immediate formation endowment")
        if kind=="birth":
            check(i<len(schedule) and schedule[i]==dict(kind="birth",step=before.step,household=e["household"]),"unexpected birth")
            check(e["person"]==len(births) and e["birth_step"]==before.step and heirs[e["household"]] is None,"invalid birth")
            births.append(e["birth_step"]);deaths.append(None);prefs.append(e["labor_preference"]);members.append(e["household"]);i+=1
        elif kind=="death":
            p=e["person"]
            check(i<len(schedule) and schedule[i]==dict(kind="death",step=before.step,person=p),"unexpected death")
            check(deaths[p] is None and members[p]==e["household"] and e["death_step"]==before.step,"invalid death")
            deaths[p]=e["death_step"];i+=1
        elif kind=="formation":
            p=e["person"];h=e["household"]
            check(i<len(schedule) and schedule[i]["kind"]=="formation" and schedule[i]["person"]==p,"unexpected formation")
            check(h==len(heirs) and deaths[p] is None and members[p]==e["origin"] and e["region"]==regions[e["origin"]],"invalid formation")
            n=schedule[i]["endowment_cents"]
            pending_endowment=(e["origin"],h,n) if n else None
            members[p]=h;heirs.append(None);regions.append(e["region"]);cash.append(0);savings.append(0);principal.append(0);i+=1
        elif kind=="dissolution":
            h=e["household"];live=sorted({m for m,x in zip(members,deaths) if x is None})
            check(h not in live and heirs[h] is None and e["heir"]==(live[0] if live else -1),"invalid dissolution")
            heirs[h]=e["heir"]
        elif kind=="cash":
            src={"household":cash,"savings":savings}[e["source"]];h=e["source_id"];k=e["destination_id"];n=e["cents"]
            check(type(n) is int and 0<n<=src[h],"unfunded estate cash")
            if e["reason"]=="estate_distribution":
                check(heirs[h] is not None and n==src[h],"invalid sweep")
                beneficiary=heirs[h];seen={h}
                while beneficiary!=-1 and heirs[beneficiary] is not None:
                    check(beneficiary not in seen,"inheritance cycle");seen.add(beneficiary);beneficiary=heirs[beneficiary]
                check((e["destination"],k)==(("government",0) if beneficiary==-1 else (e["source"],beneficiary)),"wrong heir")
            elif e["reason"]=="household_endowment":
                check(pending_endowment==(h,k,n) and e["source"]==e["destination"]=="household","wrong endowment")
                pending_endowment=None
            else:raise AssertionError("unknown cash reason")
            src[h]-=n
            if e["destination"]=="government":gov+=n
            else:{"household":cash,"savings":savings}[e["destination"]][k]+=n
        else:raise AssertionError("unknown demographic event")
    check(pending_endowment is None,"unpaid endowment")
    d=after.demography
    check(i==len(schedule) and (births,deaths,prefs,heirs,regions)==(d.birth_steps,d.death_steps,d.labor_preferences,d.heirs,d.regions),"identity replay")
    check(members==list(after.household_of_agent),"membership replay")
    check(cash==list(after.household_cash) and savings==list(after.household_savings) and gov==after.gov_cash,"estate money replay")
    check(principal==list(after.household_loan_assets_cents) and before.loans==after.loans,"loan title changed")
    check(all(np.array_equal(a,b) for a,b in zip(before.firm_owner_households,after.firm_owner_households)),"ownership changed")
    check(before.fiscal==after.fiscal,"fiscal title changed")
    if before.bank is not None:
        bank=deepcopy(before.bank);bank.deposits.extend([0]*(len(heirs)-len(old.heirs)));bank.requests.extend([0]*(len(heirs)-len(old.heirs)))
        check(bank==after.bank,"bank title changed")
    check(before.total_money()==after.total_money(),"money changed")
    check(all(cash[h]==0 and savings[h]==0 for h,x in enumerate(heirs) if x is not None),"estate not swept")
