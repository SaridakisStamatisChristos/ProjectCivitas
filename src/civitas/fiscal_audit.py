"""Independent treasury contract replay: no producer state transition is called."""
from fractions import Fraction
from copy import deepcopy

class FiscalAuditError(AssertionError):pass

def audit_fiscal(book,closing,period,scenario):
    def require(ok,message):
        if not ok:raise FiscalAuditError(message)
    raw=scenario.fiscal;data=deepcopy(book.fiscal);step=book.step
    active=list(map(int,closing.active_households()))
    balances={"household":list(book.household_cash),"savings":list(book.household_savings),
              "government":[book.government_cash],"firm":list(book.firm_cash)}
    if book.bank is not None:balances["bank"]=[book.bank["reserves"]]
    tx=period.transactions;cursor=0;events=[]
    flow=dict(issued=0,unfunded=0,accrued=0,coupon_paid=0,principal_paid=0,coupon_loss=0,principal_loss=0,remainder=0,transfer=0)
    def record(b,kind,**extra):events.append(dict(kind=kind,bond_id=b["id"],holder=b["holder"],**extra))
    def apply(t):
        n=t["cents"];balances[t["source"]][t["source_id"]]-=n;balances[t["destination"]][t["destination_id"]]+=n
        require(balances[t["source"]][t["source_id"]]>=0,"unfunded fiscal replay cash")
    def expect(src,sid,dst,did,n,reason):
        nonlocal cursor
        if not n:return
        t=dict(source=src,source_id=sid,destination=dst,destination_id=did,cents=n,reason=reason)
        require(cursor<len(tx) and tx[cursor]==t,"treasury cash settlement differs")
        apply(t);cursor+=1
    for b in data["bonds"]:
        if step<=b["opened"]:continue
        interest=Fraction(b["principal"]*b["rate_bps"]+b["remainder"],10000)
        q=int(interest);r=int((interest-q)*10000)
        b["coupon"]+=q;b["remainder"]=r;b["last_accrual"]=step;flow["accrued"]+=q
        record(b,"coupon_accrual",cents=q,remainder=r)
    mature=[b for b in data["bonds"] if step-b["opened"]>=b["term"]]
    current=[b for b in data["bonds"] if step-b["opened"]<b["term"]]
    for group,final in ((mature,True),(current,False)):
        budget=balances["government"][0];awards=[0]*len(group)
        for age in sorted({b["opened"] for b in group}):
            ix=[i for i,b in enumerate(group) if b["opened"]==age]
            weights={i:group[i]["coupon"]+(group[i]["principal"] if final else 0) for i in ix}
            total=sum(weights.values());pot=min(total,budget)
            if not total:continue
            exact={i:Fraction(pot*weights[i],total) for i in ix}
            for i in ix:awards[i]=int(exact[i])
            for i in sorted(ix,key=lambda i:(awards[i]-exact[i],group[i]["holder"],group[i]["id"]))[:pot-sum(awards[i] for i in ix)]:awards[i]+=1
            budget-=pot
        for b,n in zip(group,awards,strict=True):
            cp=min(b["coupon"],n);pp=n-cp
            for kind,amount in (("coupon_payment",cp),("principal_payment",pp)):
                if amount:
                    expect("government",0,"savings",b["holder"],amount,"fiscal_"+kind);record(b,kind,cents=amount)
            b["coupon"]-=cp;b["principal"]-=pp;flow["coupon_paid"]+=cp;flow["principal_paid"]+=pp
            if final:
                if b["coupon"]:flow["coupon_loss"]+=b["coupon"];record(b,"coupon_default",cents=b["coupon"])
                if b["principal"]:flow["principal_loss"]+=b["principal"];record(b,"principal_default",cents=b["principal"])
                flow["remainder"]+=b["remainder"];record(b,"close",remainder=b["remainder"])
    data["bonds"]=current
    issue=next((x for x in raw["issues"] if x["step"]==step),None)
    if issue:
        remaining=issue["cents"]
        for h in active:
            v=balances["savings"][h]
            n=min(remaining,int(Fraction(v*raw["savings_share_bps"],10000)),2**63-1-balances["government"][0])
            if n:
                expect("savings",h,"government",0,n,"fiscal_bond_issue")
                b=dict(id=data["next_id"],holder=h,principal=n,opened=step,term=issue["term"],rate_bps=issue["rate_bps"],coupon=0,remainder=0,last_accrual=step)
                data["next_id"]+=1;data["bonds"].append(b)
                record(b,"issue",cents=n,term=b["term"],rate_bps=b["rate_bps"],opened=step)
                flow["issued"]+=n;remaining-=n
            if not remaining:break
        flow["unfunded"]=remaining
    # The additional appropriation occurs after payroll/resource fees, wage tax
    # and ordinary redistribution, before household consumption and investment.
    after_opening={"firm_capital_contribution","bank_capital_contribution","bank_withdrawal","bank_deposit",
                   "loan_repayment","loan_interest_payment","bank_loan_repayment","bank_interest_payment",
                   "wages","resource_fee","intermediate_purchase","wage_tax","transfer"}
    while cursor<len(tx) and tx[cursor]["reason"] in after_opening:
        apply(tx[cursor]);cursor+=1
    budget=min(balances["government"][0],raw["transfer_budget_cents"])
    n=len(active)
    if n and budget:
        count=-(-n*raw["recipient_fraction_bps"]//10000)
        selected=sorted(active,key=lambda h:(balances["household"][h],h))[:count]
        q,r=divmod(budget,count)
        for j,h in enumerate(selected):
            amount=q+int(j<r)
            if amount:
                expect("government",0,"household",h,amount,"fiscal_transfer")
                events.append(dict(kind="transfer",holder=h,cents=amount));flow["transfer"]+=amount
    require(not any(t["reason"].startswith("fiscal_") for t in tx[cursor:]),"fiscal transaction outside authorized stage")
    for t in tx[cursor:]:apply(t)
    require(events==period.fiscal_transactions,"treasury event stream differs")
    require(data==closing.fiscal.to_dict(),"treasury debt state differs")
    principal=sum(b["principal"] for b in data["bonds"]);coupon=sum(b["coupon"] for b in data["bonds"])
    expected=dict(government_bond_principal_cents=principal,government_coupon_payable_cents=coupon,
        household_bond_assets_cents=principal+coupon,fiscal_bond_issuance_cents=flow["issued"],
        fiscal_unfunded_issuance_cents=flow["unfunded"],fiscal_coupon_accrued_cents=flow["accrued"],
        fiscal_coupon_payment_cents=flow["coupon_paid"],fiscal_principal_payment_cents=flow["principal_paid"],
        fiscal_coupon_default_cents=flow["coupon_loss"],fiscal_principal_default_cents=flow["principal_loss"],
        fiscal_transfer_cents=flow["transfer"],fiscal_rounding_discarded_10000th_cents=flow["remainder"],
        fiscal_budget_shortfall_cents=raw["transfer_budget_cents"]-flow["transfer"],
        government_book_net_worth_cents=balances["government"][0]-principal-coupon,fiscal_discrepancy_cents=0)
    base=sum(sum(x) for x in balances.values());reserve=sum(balances.get("bank",[]))
    expected.update(base_money_cents=base,broad_money_cents=base-balances["government"][0]-reserve+(sum(closing.bank.deposits) if closing.bank is not None else 0))
    require(all(period.metrics.get(k)==v for k,v in expected.items()),"fiscal metrics differ")
