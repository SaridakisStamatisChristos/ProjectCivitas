from copy import deepcopy
import pytest
from civitas.interbank_clearing import ClearingNetwork,PaymentOrder
from civitas.deposit_settlement import CreditPolicy
from civitas.bank_resolution import (funding_offer,fund_interbank,accrue_funding,repay_funding,
                                    resolve_bank,funded_protection)
from civitas.monetary_ledger import MonetaryLedger

C="CIV"
def network():
    n=ClearingNetwork.opening_book(entities={"cb":"central_bank","A":"bank","B":"bank",
           "h":"household","f":"firm","g":"treasury"},issuer="cb",currency=C,precision=2,
           deposits=[("hA","h","A",100),("hB","h","B",100),("fA","f","A",0),
                     ("fB","f","B",0),("gB","g","B",50)],policies={b:CreditPolicy(1000,0,1000) for b in ("A","B")})
    for b in ("A","B"):n.banks[b].subscribe_capital("h"+b,10,step=0,reference="capital")
    return n

def amount(n,id):return n.ledger.position(id)["principal_minor"]

def run_down(n):
    n.originate("loan","fA",80,step=1,rate_bps=0,maturity_step=4,reference="loan")
    n.submit(PaymentOrder("move","fA","fB",80,1,"payment"));n.clear(step=1)
    n.banks["A"].write_off("loan",80,0,step=4,reference="default")
    assert n.ledger.sector_book("A",C)["equity_minor"]==-70

def test_insolvency_priority_and_funded_protection():
    n=network();run_down(n)
    before=n.ledger.money()[C]
    assert before=={"base_minor":250,"broad_minor":260}
    r=resolve_bank(n,"A",protected_cap=30,step=4)
    assert r["deficit"]==70 and r["unprotected"]=={"hA":60} and r["protected"]=={"hA":10}
    assert amount(n,"hA")==20 and n.ledger.sector_book("A",C)["equity_minor"]==0
    assert n.ledger.money()[C]=={"base_minor":250,"broad_minor":190}
    assert resolve_bank(n,"A",protected_cap=30,step=4) is None
    assert funded_protection(n,r["sequence"],"gB",authorized_limit=7,step=4)["paid"]==7
    assert amount(n,"hA")==27 and amount(n,"gB")==43
    assert n.reserve_balances()=={"A":27,"B":223}
    assert n.ledger.money()[C]=={"base_minor":250,"broad_minor":197}
    snapshot=n.to_dict()
    with pytest.raises(ValueError,match="already paid"):funded_protection(n,r["sequence"],"gB",authorized_limit=10,step=4)
    assert n.to_dict()==snapshot
    assert ClearingNetwork.from_dict(snapshot).to_dict()==snapshot

def test_funded_interbank_lifecycle_and_no_base_money_creation():
    n=network()
    assert funding_offer(n,"B","A",200)==100
    before=n.ledger.money()
    fund_interbank(n,"fund","B","A",60,rate_bps=1000,maturity_step=4,step=1)
    assert n.reserve_balances()=={"A":160,"B":90}
    assert n.ledger.money()==before
    accrue_funding(n,"fund",6,step=2)
    assert n.ledger.sector_book("B",C)["equity_minor"]==16
    assert n.ledger.sector_book("A",C)["equity_minor"]==4
    before_state=n.ledger.to_dict()
    with pytest.raises(ValueError,match="interest ranks"):repay_funding(n,"fund",1,component="principal",step=2)
    assert n.ledger.to_dict()==before_state
    repay_funding(n,"fund",6,component="interest",step=2)
    repay_funding(n,"fund",60,component="principal",step=2)
    assert n.reserve_balances()=={"A":94,"B":156}
    assert n.ledger.money()==before
    assert n.ledger.position("fund")["status"]=="closed"

def test_interbank_debt_absorbs_losses_before_deposits():
    n=network()
    fund_interbank(n,"fund","B","A",60,rate_bps=0,maturity_step=8,step=1)
    n.originate("loan","fA",80,step=1,rate_bps=0,maturity_step=4,reference="loan")
    n.banks["A"].write_off("loan",80,0,step=4,reference="default")
    r=resolve_bank(n,"A",protected_cap=30,step=4)
    assert r["junior_debt"]=={"fund":60} and r["unprotected"]=={"fA":6,"hA":4} and not r["protected"]
    assert amount(n,"fA")==74 and amount(n,"hA")==86
    assert n.ledger.sector_book("A",C)["equity_minor"]==0
    assert n.ledger.sector_book("B",C)["equity_minor"]==-50
    r2=resolve_bank(n,"B",protected_cap=30,step=4)
    assert r2["deficit"]==50
    assert n.ledger.sector_book("B",C)["equity_minor"]==0
    assert n.ledger.money()[C]["base_minor"]==250
    assert n.ledger.audit()["journal_events"]>0

def test_rejected_funding_and_protection_are_atomic():
    n=network();before=n.to_dict()
    with pytest.raises(ValueError):fund_interbank(n,"bad","B","A",101,rate_bps=0,maturity_step=3,step=1)
    with pytest.raises(ValueError):fund_interbank(n,"bad","A","A",1,rate_bps=0,maturity_step=3,step=1)
    assert n.to_dict()==before
    run_down(n);r=resolve_bank(n,"A",protected_cap=30,step=4)
    before=n.to_dict()
    with pytest.raises(ValueError):funded_protection(n,r["sequence"],"hB",authorized_limit=10,step=4)
    with pytest.raises(ValueError):funded_protection(n,r["sequence"],"gB",authorized_limit=-1,step=4)
    assert n.to_dict()==before
    assert funded_protection(n,r["sequence"],"gB",authorized_limit=0,step=4)["paid"]==0
    assert n.to_dict()==before

@pytest.mark.parametrize("cap",[0,1,20,30,90,1000])
def test_priority_cap_boundary(cap):
    n=network();run_down(n)
    result=resolve_bank(n,"A",protected_cap=cap,step=4)
    assert sum(result["unprotected"].values())+sum(result["protected"].values())==70
    assert sum(result["protected"].values())==max(0,70-max(0,90-cap))
    assert amount(n,"hA")==20
    assert n.ledger.sector_book("A",C)["equity_minor"]==0
    assert MonetaryLedger.from_dict(n.ledger.to_dict()).to_dict()==n.ledger.to_dict()
