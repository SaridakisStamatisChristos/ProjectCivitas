import pytest
from civitas.financial_contract import (Party,Account,Posting,ReferenceLedger,cash,pair,
    claim_origination,claim_payment,claim_accrual,claim_writeoff,deposit,withdrawal,transfer,
    accrual_cents,scheduled_principal,bank_lending_capacity)

H=Party("household",0); F=Party("firm",0); G=Party("government",0); B=Party("bank",0)

def ledger():
    opening={}
    for p,n in [(H,1000),(F,100),(G,0),(B,0)]:
        opening[cash(p)]=n;opening[Account(p,"equity")]=-n
    return ReferenceLedger(opening)

def test_direct_claim_cash_and_interest_oracle():
    j=ledger();m=j.base_money()
    j.post("segregate cash",Posting(cash(H),-200),Posting(Account(H,"savings_cash"),200))
    j.post("advance",*claim_origination(H,F,"principal","L",200,funding=Account(H,"savings_cash")))
    j.post("interest accrual",*claim_accrual(H,F,"L",7))
    j.post("interest payment",*claim_payment(H,F,"interest","L",3,destination=Account(H,"savings_cash")))
    j.post("principal payment",*claim_payment(H,F,"principal","L",50,destination=Account(H,"savings_cash")))
    j.post("interest writeoff",*claim_writeoff(H,F,"interest","L",4))
    j.post("principal writeoff",*claim_writeoff(H,F,"principal","L",150))
    assert j.base_money()==m==j.broad_money()
    assert j.equity(H)==853 and j.equity(F)==247
    assert j.consolidated_real_and_base()==m

def test_deposit_backed_cash_loan_broad_money():
    j=ledger()
    j.post("fund bank",*transfer(H,B,100))
    j.post("deposit",*deposit(H,B,"D",400))
    assert j.reserves(B)==500 and j.deposits(B)==400 and j.equity(B)==100
    before=j.broad_money()
    assert bank_lending_capacity(reserves=500,deposits=400,equity=100,loan_assets=0,reserve_bps=2500,capital_bps=2000)==400
    j.post("cash-backed bank loan",*claim_origination(B,F,"principal","BL",300))
    assert j.base_money()==1100 and j.broad_money()==before+300
    j.post("withdraw",*withdrawal(H,B,"D",50))
    j.post("repayment",*claim_payment(B,F,"principal","BL",100))
    j.post("default",*claim_writeoff(B,F,"principal","BL",200))
    assert j.equity(B)==-100 and j.broad_money()==before+200
    j.post("matched deposit haircut",*claim_writeoff(H,B,"deposit","D",100))
    assert j.equity(B)==0 and j.base_money()==1100

def test_fiscal_debt_entries():
    j=ledger()
    j.post("issue bond",*claim_origination(H,G,"bond","G1",200))
    j.post("transfer",*transfer(G,F,50))
    j.post("tax",*transfer(F,G,20))
    j.post("coupon cash",*transfer(G,H,10))
    j.post("redeem",*claim_payment(H,G,"bond","G1",160))
    assert j.base_money()==1100
    assert j.balances[pair(H,G,"bond","G1")[0]]==40

def test_unmatched_and_unfunded_operations_atomic():
    j=ledger();before=j.balances.copy()
    with pytest.raises(ValueError):
        j.post("bad",Posting(cash(H),-5),Posting(Account(H,"result"),5))
    with pytest.raises(ValueError):
        j.post("unfunded",*transfer(F,H,101))
    a,b=pair(H,F,"principal","L")
    with pytest.raises(ValueError):
        j.post("unmatched claim",Posting(a,10),Posting(Account(H,"result"),-10))
    assert j.balances==before and not j.journal

def test_rational_carry_and_amortization():
    remainder=total=0
    for _ in range(10):
        cents,remainder=accrual_cents(7,1500,remainder);total+=cents
    assert total==10 and remainder==5000
    assert [scheduled_principal(101,3,i) for i in range(4)]==[0,33,67,101]
    assert accrual_cents(1000,0)==(0,0)
