"""M3.4: explicit opening-information monetary rules, bps per period.

Feedback is a bounded Taylor-style rule on a fixed posted-quote basket
and synthetic reference net output, not measured consumer inflation/GDP.
Adaptive expectation = most recent completed period's basket inflation.
No rule changes current-period real output or prices directly.
"""
from fractions import Fraction
from math import floor
from civitas.monetary_ledger import bounded


def validate(c):
    p=c.central_bank_rule
    common={'mode','floor_bps','cap_bps'}
    if not c.central_bank_enabled or c.central_bank_rate_bps is None or c.market_rate_policy is None:
        raise ValueError('monetary rule requires issuer rate and market pricing')
    if type(p) is not dict or p.get('mode') not in ('fixed','scheduled','feedback'):
        raise ValueError('invalid monetary rule')
    mode=p['mode'];extra={'fixed':set(),'scheduled':{'schedule'},'feedback':{'inflation_target_bps','output_target_minor','inflation_gain_bps','output_gain_bps'}}[mode]
    if mode=='feedback' and 'inflation_periods' in p:
        extra=extra|{'inflation_periods'};bounded(p['inflation_periods'],'inflation averaging window',1,40)
    if mode=='feedback' and 'inertia_bps' in p:
        extra=extra|{'inertia_bps'};bounded(p['inertia_bps'],'rate inertia',0,9999)
    if set(p)!=common|extra:raise ValueError('invalid monetary rule fields')
    lo=bounded(p['floor_bps'],'rule floor',0,10000);hi=bounded(p['cap_bps'],'rule cap',lo,10000)
    bounded(c.central_bank_rate_bps,'neutral rate',lo,hi)
    if hi>c.market_rate_policy['cap_bps']:raise ValueError('rule cap above lending rate cap')
    if c.central_bank_facility is not None and hi>c.central_bank_facility['rate_bps']:
        raise ValueError('rule cap exceeds fixed facility corridor ceiling')
    if mode=='scheduled':
        if type(p['schedule']) is not list:raise ValueError('invalid rate schedule')
        last=-1
        for row in p['schedule']:
            if type(row) is not dict or set(row)!={'step','rate_bps'}:raise ValueError('invalid rate shock')
            last=bounded(row['step'],'rate shock step',last+1)
            bounded(row['rate_bps'],'scheduled rate',lo,hi)
    if mode=='feedback':
        bounded(p['inflation_target_bps'],'inflation target',-10000,10000)
        bounded(p['output_target_minor'],'reference output target',1)
        for k in ('inflation_gain_bps','output_gain_bps'):bounded(p[k],k,0,30000)


def initial_basket(c):
    return sum(s.price_cents*c.firms_per_sector for s in c.sectors)


def potential(c,step):
    """Reference output target, on the declared productivity trend when there is one."""
    from civitas.macro_closure import get,growth
    g=get(c,'trend');n=c.central_bank_rule['output_target_minor']
    return n if g is None else n*growth(g['productivity_bps'],step)//10**9


def decision(c,step,history):
    p=c.central_bank_rule
    if p is None:return None
    if len(history)!=step:raise ValueError('monetary rule history length differs')
    rate=c.central_bank_rate_bps;inflation=gap=None
    if p['mode']=='scheduled':
        for row in p['schedule']:
            if row['step']>step:break
            rate=row['rate_bps']
    elif p['mode']=='feedback' and history:
        n=min(step,p.get('inflation_periods',1))
        prev=history[-1];base=history[step-1-n]['basket'] if step>n else initial_basket(c)
        inflation=(prev['basket']-base)*10000//(base*n)
        goal=potential(c,step-1);gap=(prev['output']-goal)*10000//goal
        rate+=(p['inflation_gain_bps']*(inflation-p['inflation_target_bps'])+p['output_gain_bps']*gap)//10000
    extra={}
    if p['mode']=='feedback' and 'inertia_bps' in p:
        # Only part of the way to the rule's rate each quarter, in ten-thousandths of a basis
        # point so that small steps are not lost to rounding.
        k=p['inertia_bps'];last=history[-1]['decision']['gradual_rate'] if history else rate*10000
        slow=(last*k+rate*10000*(10000-k))//10000
        slow=max(p['floor_bps']*10000,min(p['cap_bps']*10000,slow))
        extra=dict(gradual_rate=slow);rate=(slow+5000)//10000
    return dict(step=step,mode=p['mode'],information_step=step-1 if history else None,
                expected_inflation_bps=inflation,output_gap_bps=gap,unclipped_rate_bps=rate,
                rate_bps=max(p['floor_bps'],min(p['cap_bps'],rate)),**extra)


def audit_decision(c,step,history):
    """Independent rational arithmetic and schedule selection."""
    p=c.central_bank_rule
    if p is None:return None
    raw=c.central_bank_rate_bps;pi=y=None
    if p['mode']=='scheduled':
        eligible=[r['rate_bps'] for r in p['schedule'] if r['step']<=step]
        if eligible:raw=eligible[-1]
    elif p['mode']=='feedback' and step:
        span=min(step,p.get('inflation_periods',1))
        old=initial_basket(c) if step==span else history[step-1-span]['basket']
        pi=floor(10000*(Fraction(history[step-1]['basket'],old)-1)/span)
        y=floor(10000*(Fraction(history[step-1]['output'],potential(c,step-1))-1))
        raw+=floor(Fraction(p['inflation_gain_bps']*(pi-p['inflation_target_bps'])+p['output_gain_bps']*y,10000))
    more={}
    if p['mode']=='feedback' and 'inertia_bps' in p:
        before=Fraction(history[step-1]['decision']['gradual_rate']) if step else Fraction(raw*10000)
        x=floor(before+(raw*10000-before)*Fraction(10000-p['inertia_bps'],10000))
        x=min(max(x,p['floor_bps']*10000),p['cap_bps']*10000)
        more['gradual_rate']=x;raw=floor(Fraction(x,10000)+Fraction(1,2))
    return dict(step=step,mode=p['mode'],information_step=step-1 if step else None,
                expected_inflation_bps=pi,output_gap_bps=y,unclipped_rate_bps=raw,
                rate_bps=min(max(raw,p['floor_bps']),p['cap_bps']),**more)


def effective_rate(c,step,history,*,audit=False):
    if c.central_bank_rule is None:return c.central_bank_rate_bps
    return (audit_decision if audit else decision)(c,step,history)['rate_bps']


def record(state,c,chosen,production,intermediate):
    h=state.deposit_bridge.policy_history
    refs=[s.price_cents for s in c.sectors]
    output=sum((sum(int(v) for v in production[k*c.firms_per_sector:(k+1)*c.firms_per_sector])-int(intermediate[k]))*p for k,p in enumerate(refs))
    h.append(dict(decision=dict(chosen),basket=sum(int(v) for v in state.prices),output=output))


def validate_history(state,c):
    h=state.deposit_bridge.policy_history
    if c.central_bank_rule is None:
        if h is not None:raise ValueError('unexpected monetary rule history')
        return
    if type(h) is not list or len(h)!=state.step:raise ValueError('invalid monetary rule history length')
    for i,r in enumerate(h):
        if type(r) is not dict or set(r)!={'decision','basket','output'} or type(r['basket']) is not int or r['basket']<=0 or type(r['output']) is not int:
            raise ValueError('invalid historical monetary observation')
        if r['decision']!=audit_decision(c,i,h):raise ValueError('historical monetary policy decision differs')
    if h and h[-1]['basket']!=sum(int(v) for v in state.prices):raise ValueError('policy history closing basket differs')
    total=sum(int(v)*s.price_cents for v,s in zip(state.cumulative_output,c.sectors,strict=True))
    if len(state.network_inputs_used):total-=sum(int(v)*s.price_cents for v,s in zip(state.network_inputs_used,c.sectors,strict=True))
    from civitas.macro_behaviour import genesis_output_value
    total-=genesis_output_value(c)  # declared pre-genesis stock is not period output
    if sum(r['output'] for r in h)!=total:raise ValueError('policy history cumulative reference output differs')
