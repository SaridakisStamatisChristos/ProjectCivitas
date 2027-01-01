"""Dated, lender-authorized refinancing of actual mature firm claims.

No mutation of existing contractual terms; a newly originated instrument funds
only the exact cash shortfall. No implicit consent or automatic rollover.
"""
from civitas.monetary_ledger import bounded
from civitas.numeric import I64_MAX


def validate(c):
    orders=c.refinancing_orders
    if orders is None:return
    if c.integrated_macro_version!=1 or c.monetary_regime!='endogenous_deposit_v1' or not c.credit_enabled or c.credit_interest_bps is None:
        raise ValueError('refinancing requires traced integrated deposit credit')
    if type(orders) is not list:raise ValueError('refinancing orders must be a list')
    seen=set()
    for r in orders:
        if type(r) is not dict or set(r)!={'step','legal_id','lender','max_principal_cents','max_rate_bps','term_periods'}:
            raise ValueError('invalid dated refinancing authorization')
        bounded(r['step'],'refinancing step');bounded(r['legal_id'],'refinancing legal ID')
        bounded(r['max_principal_cents'],'refinancing principal',1);bounded(r['max_rate_bps'],'refinancing rate',0,10000)
        bounded(r['term_periods'],'refinancing term',1,I64_MAX-r['step'])
        names={'bank'} if c.deposit_bank_count==1 else {f'bank:{i}' for i in range(c.deposit_bank_count)}
        if type(r['lender']) is not str or r['lender'] not in names:raise ValueError('invalid refinancing lender')
        key=r['step'],r['legal_id']
        if key in seen:raise ValueError('duplicate refinancing authorization')
        seen.add(key)


def execute(state,flows,c,bank_config,quotes,firm,mature,order):
    from civitas.finance import available_credit,originate
    import numpy as np
    bridge=state.deposit_bridge;ident=bridge._checked_deposit(state,'firm',firm)
    lender=bridge.credit_bank(ident);local=bridge.deposit_adapter(ident).bank
    rate=c.credit_rate_at(state.step) if quotes is None else quotes[lender]['rate_bps']
    due=sum(l.outstanding_cents+l.interest_cents for l in mature)
    cash=int(state.firm_cash[firm]);gap=max(0,due-cash)
    row=dict(legal_id=order['legal_id'],firm=firm,lender=lender,due_cents=due,shortfall_cents=gap,rate_bps=rate,
             term_periods=order['term_periods'],principal_cents=0,retired_contracts=[],new_contract=None)
    caps=np.zeros_like(state.household_savings)
    if lender!=order['lender']:reason='lender_mismatch'
    elif not gap:reason='no_mature_shortfall'
    elif gap>order['max_principal_cents'] or rate>order['max_rate_bps']:reason='authorization_limit'
    elif gap>available_credit(state,firm,caps,c.credit_max_principal_per_firm_cents,bank_config=bank_config):reason='credit_capacity'
    elif due>I64_MAX:reason='numeric_limit'
    elif local!=lender and (lambda r: due>r[local]+gap or r[local]+gap>I64_MAX or r[lender]-gap+due>I64_MAX)(bridge.network.reserve_balances()):reason='settlement_capacity'
    else:
        new_id=state.next_loan_id
        originate(state,firm,gap,caps,flows,rate_bps=rate,term_periods=order['term_periods'],bank_config=bank_config,purpose='refinancing')
        row.update(principal_cents=gap,new_contract=new_id,retired_contracts=[l.instrument_id for l in mature])
        reason='funded'
    row['status']=reason
    flows.refinancing_decisions.append(row)
