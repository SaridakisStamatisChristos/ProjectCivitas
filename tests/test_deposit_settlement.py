from copy import deepcopy
import pytest
from civitas.deposit_settlement import SingleBankSettlement, CreditPolicy
from civitas.monetary_ledger import MonetaryLedger, Instrument, Posting, claim, allowance, equity

ENTITIES={"cb":"central_bank","b":"bank","h":"household","f":"firm","g":"treasury"}
C="CIV"
POLICY=CreditPolicy(capital_bps=2000,reserve_bps=5000,borrower_limit_minor=500)


def setup():
    return SingleBankSettlement.opening_book(entities=ENTITIES,bank="b",issuer="cb",
        currency=C,precision=2,deposits=[("h","h",1000),("f","f",100),("g","g",0)],
        policy=POLICY)


def test_single_bank_real_journal_lifecycle():
    s=setup();m=s.ledger
    assert m.money()[C]=={"base_minor":1100,"broad_minor":1100}
    assert s.credit_headroom("f")==0
    s.subscribe_capital("h",200,step=0,reference="capital")
    assert s.credit_headroom("f")==500
    assert m.sector_book("b",C)=={"assets_minor":1100,"liabilities_minor":900,"equity_minor":200}
    s.originate("loan","f",300,rate_bps=1000,maturity_step=5,step=1,reference="capital_goods")
    assert m.money()[C]=={"base_minor":1100,"broad_minor":1200}
    assert m.position("f")["principal_minor"]==400
    before_f=m.sector_book("f",C)["equity_minor"]
    before_h=m.sector_book("h",C)["equity_minor"]
    s.pay("f","h",80,step=1,reference="wages")
    assert m.sector_book("f",C)["equity_minor"]==before_f-80
    assert m.sector_book("h",C)["equity_minor"]==before_h+80
    assert m.money()[C]["broad_minor"]==1200
    s.pay("h","g",10,step=1,reference="tax")
    assert m.money()[C]["broad_minor"]==1190
    s.accrue_interest("loan",30,step=2,reference="accrual")
    assert m.sector_book("b",C)["equity_minor"]==230
    assert m.money()[C]["broad_minor"]==1190
    s.pay_interest("loan","f",30,step=2,reference="interest")
    assert m.money()[C]["broad_minor"]==1160
    s.provision("loan",100,step=2,reference="risk")
    assert m.sector_book("b",C)["equity_minor"]==130
    assert m.money()[C]["broad_minor"]==1160
    s.repay("loan","f",100,step=2,reference="principal")
    assert m.money()[C]["broad_minor"]==1060
    assert m.position("loan")["allowance_minor"]==100
    s.repay("loan","f",150,step=3,reference="principal")
    assert m.position("loan")["principal_minor"]==50
    assert m.position("loan")["allowance_minor"]==50
    assert m.sector_book("b",C)["equity_minor"]==180
    assert m.money()[C]["broad_minor"]==910
    before=m.position("f")["principal_minor"]
    s.write_off("loan",50,0,step=5,reference="default")
    assert m.position("loan")["status"]=="closed"
    assert m.position("f")["principal_minor"]==before==40
    assert m.sector_book("b",C)["equity_minor"]==180
    assert m.audit()["money"][C]=={"base_minor":1100,"broad_minor":910}
    restored=MonetaryLedger.from_dict(m.to_dict())
    assert restored.to_dict()==m.to_dict()


def test_credit_bounds_and_transaction_rejection():
    s=setup();m=s.ledger
    before=m.to_dict()
    with pytest.raises(ValueError):
        s.originate("loan","f",1,rate_bps=0,maturity_step=4,step=1,reference="loan")
    assert m.to_dict()==before
    s.subscribe_capital("h",10,step=0,reference="capital")
    assert s.credit_headroom("f")==50
    before=m.to_dict()
    for attempt in (lambda:s.originate("loan","f",51,rate_bps=0,maturity_step=4,step=1,reference="loan"),
                    lambda:s.pay("f","h",101,step=1,reference="unfunded"),
                    lambda:s.pay("f","h",True,step=1,reference="invalid"),
                    lambda:s.subscribe_capital("f",1,step=1,reference="invalid")):
        with pytest.raises(ValueError):
            attempt()
        assert m.to_dict()==before
    s.originate("loan","f",50,rate_bps=0,maturity_step=4,step=1,reference="loan")
    assert s.credit_headroom("f")==0
    before=m.to_dict()
    with pytest.raises(ValueError):
        s.provision("loan",51,step=1,reference="invalid")
    with pytest.raises(ValueError):
        s.repay("loan","h",1,step=1,reference="wrong_debtor")
    assert m.to_dict()==before


def test_partial_unprovided_loss_and_interest_priority():
    s=setup();m=s.ledger
    s.subscribe_capital("h",200,step=0,reference="capital")
    s.originate("loan","f",100,rate_bps=1000,maturity_step=5,step=1,reference="loan")
    s.accrue_interest("loan",10,step=2,reference="accrual")
    s.provision("loan",20,step=2,reference="risk")
    before=m.to_dict()
    with pytest.raises(ValueError):
        s.repay("loan","f",1,step=2,reference="principal")
    assert m.to_dict()==before
    money=m.money()
    eq=m.sector_book("b",C)["equity_minor"]
    s.write_off("loan",30,10,step=3,reference="partial_loss")
    assert m.position("loan")["principal_minor"]==70
    assert m.position("loan")["interest_minor"]==0
    assert m.position("loan")["allowance_minor"]==0
    assert m.sector_book("b",C)["equity_minor"]==eq-20
    assert m.money()==money


def test_schema_one_replay_preserved_and_allowance_tamper_detected():
    old=MonetaryLedger(ENTITIES,{C:2},{C:"cb"},schema_version=1)
    inst=Instrument("loan","loan",C,"b","f",0,3)
    old.transact(sequence=0,step=0,kind="open",reference="old",opened=(inst,),
        postings=(Posting(claim("loan","asset"),10),Posting(equity("b",C),-10),
                  Posting(claim("loan","liability"),-10),Posting(equity("f",C),10)))
    d=old.to_dict()
    assert d["schema_version"]==1 and allowance("loan") not in d["balances"]
    assert MonetaryLedger.from_dict(d).to_dict()==d
    with pytest.raises(ValueError):
        SingleBankSettlement(old,"b",C,POLICY)
    s=setup()
    s.subscribe_capital("h",200,step=0,reference="capital")
    s.originate("loan","f",100,rate_bps=0,maturity_step=5,step=1,reference="loan")
    s.provision("loan",40,step=1,reference="risk")
    bad=deepcopy(s.ledger.to_dict());bad["balances"][allowance("loan")]=-41
    with pytest.raises(ValueError):
        MonetaryLedger.from_dict(bad)
