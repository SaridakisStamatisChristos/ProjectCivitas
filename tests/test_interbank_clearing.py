from copy import deepcopy
from itertools import permutations
import pytest
from civitas.deposit_settlement import CreditPolicy
from civitas.interbank_clearing import ClearingNetwork, PaymentOrder

C="CIV"
ENTITIES={"cb":"central_bank","A":"bank","B":"bank","h":"household","f":"firm","g":"treasury"}
POLICIES={b:CreditPolicy(1000,0,1000) for b in ("A","B")}

def network():
    n=ClearingNetwork.opening_book(entities=ENTITIES,issuer="cb",currency=C,precision=2,
        deposits=[("hA","h","A",100),("hB","h","B",100),("fA","f","A",0),
                  ("fB","f","B",0),("gB","g","B",0)],policies=POLICIES)
    for b in ("A","B"):
        n.banks[b].subscribe_capital("h"+b,10,step=0,reference="capital")
    return n

def amount(n,id):return n.ledger.position(id)["principal_minor"]
def order(id,src,dst,cents,step=1):return PaymentOrder(id,src,dst,cents,step,"purchase")

def test_same_bank_and_cross_bank_reserves_exact():
    n=network()
    n.submit(order("01","hA","fA",20));n.submit(order("02","fA","fB",15))
    assert [r["status"] for r in n.clear(step=1)]==["settled","settled"]
    assert n.reserve_balances()=={"A":85,"B":115}
    assert [amount(n,i) for i in ("hA","fA","fB")]==[70,5,15]
    assert n.ledger.money()[C]=={"base_minor":200,"broad_minor":180}
    for b in ("A","B"):assert n.ledger.sector_book(b,C)["equity_minor"]==10
    assert n.audit()["settled_count"]==2
    assert ClearingNetwork.from_dict(n.to_dict()).to_dict()==n.to_dict()

def test_liquidity_queue_no_pooling_no_double_credit_and_recovery():
    n=network()
    n.originate("loan","fA",100,step=1,rate_bps=0,maturity_step=4,reference="loan")
    n.submit(order("01","hA","hB",90,2));n.clear(step=2)
    assert n.reserve_balances()=={"A":10,"B":190}
    n.submit(order("02","fA","fB",50,2))
    before=n.ledger.to_dict()
    assert n.clear(step=2)==[{"id":"02","status":"pending","reason":"insufficient_reserves"}]
    assert n.ledger.to_dict()==before and amount(n,"fB")==0
    restored=ClearingNetwork.from_dict(n.to_dict())
    for x in (n,restored):
        x.submit(order("03","hB","hA",60,3))
        assert [r["status"] for r in x.clear(step=3)]==["pending","settled"]
        assert [r["status"] for r in x.clear(step=3)]==["settled"]
        assert x.clear(step=3)==[]
        assert amount(x,"fB")==50
        assert x.reserve_balances()=={"A":20,"B":180}
        with pytest.raises(ValueError):x.submit(order("02","fA","fB",50,3))
    assert restored.to_dict()==n.to_dict()

def test_stable_batch_order_independent_of_submission_order():
    orders=[order("a","hA","fB",60),order("b","hA","hB",40),order("c","hB","hA",20)]
    expected=None
    for sequence in permutations(orders):
        n=network()
        for o in sequence:n.submit(o)
        n.clear(step=1)
        if expected is None:expected=n.to_dict()
        else:assert n.to_dict()==expected
    assert expected["settled"].keys()=={"a","c"}

def test_credit_selection_cross_bank_service_and_default():
    n=network()
    assert n.select_credit_account("f",100,preferred_banks=("B","A"))=="fB"
    assert n.select_credit_account("f",101) is None
    n.originate("loan","fA",80,step=1,rate_bps=1000,maturity_step=5,reference="loan")
    n.submit(order("move","fA","fB",80,1));n.clear(step=1)
    n.banks["A"].accrue_interest("loan",8,step=2,reference="interest")
    assert n.reserve_balances()=={"A":20,"B":180}
    before=n.ledger.to_dict()
    with pytest.raises(ValueError):n.service("loan","fB",1,component="principal",step=2,reference="bad")
    assert n.ledger.to_dict()==before
    n.service("loan","fB",8,component="interest",step=2,reference="interest_paid")
    n.service("loan","fB",60,component="principal",step=2,reference="principal")
    assert n.reserve_balances()=={"A":88,"B":112}
    assert n.ledger.money()[C]=={"base_minor":200,"broad_minor":192}
    before=n.ledger.money()
    n.banks["A"].write_off("loan",20,0,step=5,reference="default")
    assert n.ledger.money()==before and amount(n,"fB")==12
    assert n.ledger.sector_book("A",C)["equity_minor"]==-2

def test_invalid_or_cancelled_instruction_and_tamper():
    n=network();n.submit(order("a","hA","hB",10));n.cancel("a",step=1)
    before=n.to_dict()
    with pytest.raises(ValueError):n.submit(order("a","hA","hB",10))
    with pytest.raises(ValueError):n.submit(order("bad","hA","hA",1))
    with pytest.raises(ValueError):n.clear(step=0)
    assert n.to_dict()==before
    n.submit(order("b","hA","gB",10));n.clear(step=1)
    assert n.ledger.money()[C]["broad_minor"]==170
    for change in (lambda d:d["settled"].update(b=0),
                   lambda d:d["orders"][1].update(amount=11),
                   lambda d:d["settled"].pop("b"),
                   lambda d:d["cancelled"].update(a=-1)):
        bad=deepcopy(n.to_dict());change(bad)
        with pytest.raises(ValueError):ClearingNetwork.from_dict(bad)

def test_cross_bank_service_liquidity_failure_atomic():
    n=network()
    n.originate("loan","fA",80,step=1,rate_bps=0,maturity_step=5,reference="loan")
    n.submit(order("move","fA","fB",80));n.clear(step=1)
    n.originate("other","fB",100,step=1,rate_bps=0,maturity_step=5,reference="other")
    n.submit(order("drain","hB","hA",90,2));n.submit(order("drain2","fB","fA",80,2));n.clear(step=2)
    assert n.reserve_balances()["B"]==10 and amount(n,"fB")==100
    before=n.ledger.to_dict()
    with pytest.raises(ValueError,match="reserves"):
        n.service("loan","fB",20,component="principal",step=2,reference="unfunded")
    assert n.ledger.to_dict()==before
