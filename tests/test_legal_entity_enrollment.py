"""M6.2 monetary substrate: new legal identities never inherit old claims."""
from copy import deepcopy
import pytest
from civitas.monetary_ledger import MonetaryLedger, Instrument, Posting, claim

C='CIV'
ENTITIES={'issuer':'central_bank','bank':'bank','f:0':'firm'}


def ledger(version=3):
    m=MonetaryLedger(ENTITIES,{C:2},{C:'issuer'},schema_version=version)
    m.transact(sequence=0,step=0,kind='originate',reference='old',opened=(
        Instrument('firm:0','deposit',C,'f:0','bank',0),
        Instrument('old-loan','loan',C,'bank','f:0',0,4)),postings=(
        Posting(claim('old-loan','asset'),100),Posting(claim('old-loan','liability'),-100),
        Posting(claim('firm:0','asset'),100),Posting(claim('firm:0','liability'),-100)))
    return m


def test_fresh_identity_has_no_money_or_inherited_debt_and_replays():
    m=ledger();old=m.position('old-loan');opening=m.money()
    e=m.enroll_firm(1,'bank',C,step=2)
    assert e.money_delta==() and m.money()==opening
    assert m.position('firm:1')['principal_minor']==0
    assert m.position('old-loan')==old
    assert m.sector_book('f:1',C)=={'assets_minor':0,'liabilities_minor':0,'equity_minor':0}
    # Subsequent separately funded credit belongs to the new legal entity only.
    m.transact(sequence=m.next_sequence,step=3,kind='originate',reference='new',opened=(
        Instrument('new-loan','loan',C,'bank','f:1',3,6),),postings=(
        Posting(claim('new-loan','asset'),25),Posting(claim('new-loan','liability'),-25),
        Posting(claim('firm:1','asset'),25),Posting(claim('firm:1','liability'),-25)))
    assert m.money()[C]['broad_minor']==125
    assert m.position('new-loan')['debtor']=='f:1' and m.position('old-loan')==old
    assert MonetaryLedger.from_dict(m.to_dict()).to_dict()==m.to_dict()
    assert m.audit()['journal_events']==3


def test_atomic_enrollment_and_legacy_mode():
    m=ledger();before=m.to_dict()
    for args in [(0,'bank',C,1),(2,'bank',C,1),(1,'missing',C,1),(1,'bank','BAD',1),(1,'bank',C,0),(True,'bank',C,1)]:
        n,b,c,t=args
        with pytest.raises(ValueError):m.enroll_firm(n,b,c,step=t)
        assert m.to_dict()==before
    m.enroll_firm(1,'bank',C,step=1)
    before=m.to_dict()
    with pytest.raises(ValueError):m.enroll_firm(1,'bank',C,step=2)
    assert m.to_dict()==before
    old=ledger(2);old_before=old.to_dict()
    with pytest.raises(ValueError):old.enroll_firm(1,'bank',C,step=1)
    assert old.to_dict()==old_before and 'genesis_entities' not in old_before


def test_causal_replay_rejects_enrollment_tampering():
    m=ledger();m.enroll_firm(1,'bank',C,step=1);raw=m.to_dict()
    for tamper in (
        lambda x:x['genesis_entities'].update({'f:1':'firm'}),
        lambda x:x['events'][1].update(reference='f:0'),
        lambda x:x['events'][1]['opened'][0].update(creditor='f:0'),
        lambda x:x['events'][1]['opened'][0].update(id='firm:0'),
        lambda x:x['events'][1].update(kind='open_deposit'),
        lambda x:x['events'][1].update(step=0),
        lambda x:x['entities'].pop('f:1'),
    ):
        bad=deepcopy(raw);tamper(bad)
        with pytest.raises(ValueError):MonetaryLedger.from_dict(bad)
