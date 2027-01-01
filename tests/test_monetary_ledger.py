from copy import deepcopy
import pytest
from civitas.monetary_ledger import MonetaryLedger, Instrument, Posting, claim, equity
from civitas.numeric import I64_MAX

C = "CIV"
ENTITIES = {"cb":"central_bank", "bank":"bank", "h":"household", "f":"firm", "g":"treasury"}
def fresh():
    return MonetaryLedger(ENTITIES, {C:2}, {C:"cb"})
def i(ident, kind, creditor, debtor, step=0, maturity=None, rate=0):
    return Instrument(ident, kind, C, creditor, debtor, step, maturity, rate)
def a(ident, component="principal"):
    return claim(ident,"asset",component)
def l(ident, component="principal"):
    return claim(ident,"liability",component)
def eq(owner):
    return equity(owner,C)
def tx(ledger, pairs=(), *, step=0, opened=(), closed=(), kind="test"):
    return ledger.transact(sequence=ledger.next_sequence, step=step, kind=kind, reference="fixture",
        postings=tuple(Posting(k,v) for k,v in pairs), opened=opened, closed=closed)

def issue(ledger, amount=1000):
    return tx(ledger, [(a("h_cash"),amount),(eq("h"),-amount),
                       (l("h_cash"),-amount),(eq("cb"),amount)],
              opened=(i("h_cash","currency","h","cb"),))

def test_hand_calculated_base_broad_lifecycle_and_replay():
    m=fresh()
    issue(m)
    tx(m, [(a("vault"),500),(eq("bank"),-500),(l("vault"),-500),(eq("cb"),500),
           (a("res"),400),(eq("bank"),-400),(l("res"),-400),(eq("cb"),400)],
       opened=(i("vault","currency","bank","cb"),i("res","reserve","bank","cb")))
    assert m.money()[C]=={"base_minor":1900,"broad_minor":1000}
    # Cash deposit: four currency reclassification legs plus matched deposit.
    e=tx(m, [(a("h_cash"),-100),(a("vault"),100),(l("h_cash"),100),(l("vault"),-100),
             (a("h_dep"),100),(l("h_dep"),-100)],
         opened=(i("h_dep","deposit","h","bank"),))
    assert e.money_delta==()
    assert m.money()[C]=={"base_minor":1900,"broad_minor":1000}
    # Bank loan/deposit origination has no reserve or currency movement.
    e=tx(m,[(a("loan"),300),(l("loan"),-300),(a("f_dep"),300),(l("f_dep"),-300)],
       step=1,opened=(i("loan","loan","bank","f",1,5,1000),i("f_dep","deposit","f","bank",1)))
    assert e.money_delta==((C,0,300),)
    assert m.money()[C]=={"base_minor":1900,"broad_minor":1300}
    e=tx(m,[(a("loan"),-100),(l("loan"),100),(a("f_dep"),-100),(l("f_dep"),100)],step=2)
    assert e.money_delta==((C,0,-100),)
    assert m.position("loan")["principal_minor"]==200
    # Accrual changes claims and equity, never deposit balances.
    tx(m,[(a("loan","interest"),10),(eq("bank"),-10),
          (l("loan","interest"),-10),(eq("f"),10)],step=2)
    assert m.money()[C]=={"base_minor":1900,"broad_minor":1200}
    tx(m,[(a("loan"),-200),(eq("bank"),200),(l("loan"),200),(eq("f"),-200),
          (a("loan","interest"),-10),(eq("bank"),10),
          (l("loan","interest"),10),(eq("f"),-10)],step=3,closed=("loan",))
    assert m.position("loan")["status"]=="closed"
    assert m.position("f_dep")["principal_minor"]==200
    assert m.money()[C]=={"base_minor":1900,"broad_minor":1200}
    assert m.audit()["journal_events"]==7
    restored=MonetaryLedger.from_dict(m.to_dict())
    assert restored.to_dict()==m.to_dict()
    assert restored.events==m.events

def test_invalid_transactions_are_atomic_and_ids_are_not_reused():
    m=fresh();issue(m)
    before=m.to_dict()
    cases=[
        lambda:tx(m,[(a("h_cash"),1)]),
        lambda:tx(m,[(a("h_cash"),-1001),(eq("h"),1001),(l("h_cash"),1001),(eq("cb"),-1001)]),
        lambda:tx(m,[(a("new"),50),(eq("bank"),-50)],
                  opened=(i("new","loan","bank","f",0,3),)),
        lambda:tx(m,[(a("h_cash"),True),(eq("h"),-1)]),
        lambda:tx(m,[(a("h_cash"),1.25),(eq("h"),-1)]),
        lambda:tx(m,[(a("h_cash"),1),(eq("h"),-1)],closed=("h_cash",)),
        lambda:tx(m,opened=(i("h_cash","currency","h","cb"),)),
        lambda:tx(m,opened=(i("bad","reserve","h","cb"),)),
        lambda:tx(m,opened=(i("bad","deposit","h","f"),)),
        lambda:m.transact(sequence=0,step=0,kind="test",reference="retry",closed=("h_cash",)),
    ]
    for attempt in cases:
        with pytest.raises(ValueError):
            attempt()
        assert m.to_dict()==before
    tx(m,[(a("h_cash"),-1000),(eq("h"),1000),(l("h_cash"),1000),(eq("cb"),-1000)],closed=("h_cash",))
    after=m.to_dict()
    with pytest.raises(ValueError):
        tx(m,opened=(i("h_cash","currency","h","cb"),))
    assert m.to_dict()==after

def test_overflow_and_currency_isolation():
    m=fresh();issue(m,I64_MAX)
    before=m.to_dict()
    with pytest.raises(ValueError):
        tx(m,[(a("h_cash"),1),(eq("h"),-1),(l("h_cash"),-1),(eq("cb"),1)])
    assert m.to_dict()==before
    m=MonetaryLedger(ENTITIES,{C:2,"ALT":0},{C:"cb","ALT":"cb"})
    before=m.to_dict()
    # Globally zero, but owner-currency pairs do not balance.
    with pytest.raises(ValueError):
        tx(m,[(eq("h"),1),(equity("h","ALT"),-1)])
    assert m.to_dict()==before

def test_replay_rejects_tampered_snapshot_and_money_bridge():
    m=fresh();issue(m)
    for mutate in (
        lambda d:d["money"][C].update(base_minor=999),
        lambda d:d["events"][0]["money_delta"][0].__setitem__(1,999),
        lambda d:d["balances"].update({a("h_cash"):True}),
        lambda d:d["positions"]["h_cash"].update(status="closed"),
        lambda d:d["events"][0].update(sequence=True),
    ):
        bad=deepcopy(m.to_dict());mutate(bad)
        with pytest.raises(ValueError):
            MonetaryLedger.from_dict(bad)

@pytest.mark.parametrize("principal",range(1,11))
def test_exhaustive_small_loan_and_partial_repayments(principal):
    m=fresh()
    tx(m,[(a("loan"),principal),(l("loan"),-principal),
          (a("dep"),principal),(l("dep"),-principal)],
       opened=(i("loan","loan","bank","f",0,10),i("dep","deposit","f","bank")))
    for outstanding in range(principal,0,-1):
        assert m.money()[C]=={"base_minor":0,"broad_minor":outstanding}
        assert m.position("loan")["principal_minor"]==outstanding
        tx(m,[(a("loan"),-1),(l("loan"),1),(a("dep"),-1),(l("dep"),1)],
           closed=("loan",) if outstanding==1 else ())
    assert m.audit()["money"][C]=={"base_minor":0,"broad_minor":0}
    assert m.position("loan")["status"]=="closed"


def test_broad_money_boundary_and_aggregate_overflow():
    m=MonetaryLedger({**ENTITIES,"bank2":"bank"},{C:2},{C:"cb"})
    tx(m,[(a("treasury_account"),100),(eq("g"),-100),
          (l("treasury_account"),-100),(eq("cb"),100)],
       opened=(i("treasury_account","treasury_deposit","g","cb"),))
    tx(m,[(a("gov_dep"),200),(l("gov_dep"),-200),(a("gov_loan"),200),(l("gov_loan"),-200),
          (a("interbank_dep"),50),(l("interbank_dep"),-50),(a("interbank_loan"),50),(l("interbank_loan"),-50)],
       opened=(i("gov_dep","deposit","g","bank"),i("gov_loan","loan","bank","g",0,5),
               i("interbank_dep","deposit","bank2","bank"),i("interbank_loan","loan","bank","bank2",0,5)))
    assert m.audit()["money"][C]=={"base_minor":0,"broad_minor":0}
    m=fresh()
    tx(m,[(a("big"),I64_MAX),(l("big"),-I64_MAX),(a("dep"),I64_MAX),(l("dep"),-I64_MAX)],
       step=1,opened=(i("big","loan","bank","f",1,5),i("dep","deposit","f","bank",1)))
    before=m.to_dict()
    with pytest.raises(ValueError,match="broad money"):
        tx(m,[(a("next"),1),(l("next"),-1),(a("next_dep"),1),(l("next_dep"),-1)],
           step=1,opened=(i("next","loan","bank","h",1,5),i("next_dep","deposit","h","bank",1)))
    with pytest.raises(ValueError,match="backwards"):
        tx(m,opened=(i("past","deposit","h","bank"),))
    assert m.to_dict()==before
