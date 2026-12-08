"""M6.3 dated claim marks and observed exposures on actual monetary instruments.

Marks are explicit scenario valuation assumptions, not estimated recovery
prices, new debt, payments or debt forgiveness. The existing allowance journal
recognizes the mark on bank equity and on pledged loan collateral coverage.
"""
from civitas.monetary_ledger import bounded


def validate_marks(c):
    if c.monetary_regime!='endogenous_deposit_v1' or type(c.loan_valuation_marks) is not list:
        raise ValueError('claim marks require endogenous deposits and dated entries')
    seen=set()
    for r in c.loan_valuation_marks:
        if type(r) is not dict or set(r)!={'step','loan_id','haircut_bps'}:
            raise ValueError('invalid loan valuation mark')
        bounded(r['step'],'mark step');bounded(r['loan_id'],'mark loan identity')
        bounded(r['haircut_bps'],'mark haircut',0,10000)
        key=r['step'],r['loan_id']
        if key in seen:raise ValueError('duplicate loan valuation mark')
        seen.add(key)


def mark_at(marks,step,loan_id,default):
    last=-1;value=default
    for mark in marks:
        if mark['loan_id']==loan_id and last<mark['step']<=step:
            last=mark['step'];value=mark['haircut_bps']
    return value


def observations(bridge,c,step,events):
    """Closing actual claims, valuation coverage, and distinct liquidity indicators."""
    ledger=bridge.ledger
    claims={r['id']:dict(creditor=r['creditor'],debtor=r['debtor'],kind=r['kind'],
              principal=r['principal_minor'],interest=r['interest_minor'],allowance=r.get('allowance_minor',0))
            for r in ledger.positions() if r['status']=='open'}
    banks=sorted(bridge.network.banks) if bridge.network is not None else ['bank']
    pending={b:0 for b in banks}
    for o in bridge.pending_orders():pending[claims[o['source']]['debtor']]+=o['amount']
    bank_rows={}
    for b in banks:
        assets=sum(r['principal']+r['interest']-r['allowance'] for r in claims.values() if r['creditor']==b)
        liabilities=sum(r['principal']+r['interest'] for r in claims.values() if r['debtor']==b)
        eq=ledger.sector_book(b,'CIV')['equity_minor']
        if assets-liabilities!=eq:raise AssertionError('claim graph does not reconcile bank equity')
        reserves=sum(r['principal'] for r in claims.values() if r['creditor']==b and r['kind']=='reserve')
        matured=sum(r['principal']+r['interest'] for r in bridge.funding_book()['contracts'].values()
                    if r['borrower']==b and r['maturity']<=step) if bridge.funding_book() is not None else 0
        matured+=sum(r['principal']+r['interest'] for r in bridge.facility_book().values() if r['bank']==b and r['maturity']<=step)
        bank_rows[b]=dict(assets=assets,liabilities=liabilities,equity=eq,insolvent=eq<0,
                          reserves=reserves,pending_outgoing=pending[b],matured_funding=matured,
                          gross_liquidity_gap=max(0,pending[b]+matured-reserves))
    pledges={}
    for ident,row in bridge.facility_book().items():
        col=claims.get(row['collateral']);net=col['principal']-col['allowance'] if col else 0
        coverage=net*(10000-c.central_bank_facility['haircut_bps'])//10000
        pledges[ident]=dict(collateral=row['collateral'],net=net,coverage=coverage,
                            uncovered=max(0,row['principal']-coverage))
    return dict(claims=claims,banks=bank_rows,pledges=pledges,
                resolution_order=[e['bank'] for e in events if e['kind']=='bank_resolution'],
                unresolved_insolvent=[b for b,r in bank_rows.items() if r['insolvent']],
                dated_marks=[{**r,'outstanding':f"loan:{r['loan_id']}" in claims}
                             for r in c.loan_valuation_marks or [] if r['step']==step])
