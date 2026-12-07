"""Collateral-backed central-bank advances on the authoritative monetary ledger.

Core contract: the issuer creates reserves only against an explicit bank
liability. A unique pledge identifies an existing bank-owned loan or bond.
At maturity reserves settle interest then principal; optional legal assignment
recovers only unprovided principal, and an explicitly authorized insolvency
loss is limited to the remaining deficit. No automatic refinancing.

This ledger primitive does not yet change the engine's firm servicing or bank
resolution contracts. In particular a seized claim has a new legal creditor;
its future servicing must be integrated before enabling the facility in a
Simulation scenario.
"""
from dataclasses import dataclass
from civitas.monetary_ledger import Instrument, Posting, bounded, claim, equity, token

PREFIX = 'cbfacility:'
PLEDGE = 'pledge:'
SERVICE = ('cb_facility_service', 'cb_facility_resolution')


@dataclass(frozen=True)
class FacilityPolicy:
    rate_bps: int
    term_periods: int
    haircut_bps: int
    max_outstanding_minor: int

    def __post_init__(self):
        bounded(self.rate_bps, 'facility rate per period', 0, 10000)
        bounded(self.term_periods, 'facility term', 1)
        bounded(self.haircut_bps, 'collateral haircut', 0, 10000)
        bounded(self.max_outstanding_minor, 'issuer facility ceiling', 1)


class SecuredFacility:
    def __init__(self, cb, policy):
        if type(policy) is not FacilityPolicy:
            raise ValueError('explicit facility policy required')
        self.cb, self.policy = cb, policy
        self.ledger, self.currency, self.issuer = cb.ledger, cb.currency, cb.issuer

    def active(self):
        return tuple(r for r in self.ledger.positions() if r['currency'] == self.currency
                     and r['id'].startswith(PREFIX) and r['status'] == 'open')

    def _collateral(self, bank, ident, *, step, opening):
        r = self.ledger.position(ident)
        if (r['kind'] not in ('loan', 'bond') or r['currency'] != self.currency
                or r['creditor'] != bank or r['id'].startswith(PREFIX)
                or self.ledger.entity_kind(r['debtor']) not in ('firm', 'treasury')):
            raise ValueError('ineligible collateral ownership or class')
        if opening and (r['status'] != 'open' or r['maturity_step'] <= step+self.policy.term_periods):
            raise ValueError('collateral must be outstanding through facility maturity')
        return r

    @staticmethod
    def _net(r):
        return r['principal_minor'] - r.get('allowance_minor', 0) if r['status'] == 'open' else 0

    def offer(self, bank, collateral, *, step):
        bounded(step, 'facility step')
        self.cb._reserve(bank)
        r = self._collateral(bank, collateral, step=step, opening=True)
        if self.ledger.sector_book(bank, self.currency)['equity_minor'] <= 0:
            return 0
        active = self.active()
        if any(x['provenance'] == PLEDGE+collateral for x in active):
            return 0
        headroom = self.policy.max_outstanding_minor - sum(x['principal_minor'] for x in active)
        return max(0, min(headroom, self._net(r)*(10000-self.policy.haircut_bps)//10000))

    def _post(self, step, kind, reference, pairs, opened=(), closed=()):
        return self.ledger.transact(sequence=self.ledger.next_sequence, step=step, kind=kind,
                                    reference=reference, postings=tuple(Posting(a,n) for a,n in pairs if n),
                                    opened=opened, closed=closed)

    @staticmethod
    def _pair(ident, amount, component='principal'):
        return [(claim(ident,'asset',component),amount),(claim(ident,'liability',component),-amount)]

    def advance(self, ident, bank, collateral, amount, *, step):
        token(ident); token(PLEDGE+collateral)
        if not ident.startswith(PREFIX):
            raise ValueError('facility identifier namespace required')
        bounded(amount,'facility principal',1)
        if amount > self.offer(bank,collateral,step=step):
            raise ValueError('facility exceeds collateral or issuer ceiling')
        inst = Instrument(ident,'loan',self.currency,self.issuer,bank,step,step+self.policy.term_periods,
                          self.policy.rate_bps,provenance=PLEDGE+collateral)
        return self._post(step,'cb_facility_advance',ident,
                          self._pair(ident,amount)+self._pair(self.cb._reserve(bank),amount),(inst,))

    def _claim(self, ident):
        row = self.ledger.position(ident)
        if (not ident.startswith(PREFIX) or row['kind'] != 'loan' or row['currency'] != self.currency
                or row['creditor'] != self.issuer or row['status'] != 'open'
                or not row['provenance'].startswith(PLEDGE) or row.get('allowance_minor',0)):
            raise ValueError('not an open issuer facility claim')
        return row

    def service(self, ident, *, step, enforce_collateral=False, authorize_loss=False, maintain_coverage=False):
        """Settle a dated facility atomically; return observed quantities.

        Rate is fixed at origination. Floor interest per period on outstanding
        principal, with no fractional carry; elapsed unserviced periods accrue
        simple interest. Principal is due only at maturity. Collateral and loss
        enforcement are explicit choices; absent authority arrears remain.
        """
        r = self._claim(ident); bank = r['debtor']
        bounded(step,'facility servicing step',r['opened_step']+1)
        if any(type(x) is not bool for x in (enforce_collateral,authorize_loss,maintain_coverage)):
            raise ValueError('explicit facility resolution and margin authority required')
        if authorize_loss and not enforce_collateral:
            raise ValueError('loss requires prior collateral enforcement')
        mature = step >= r['maturity_step']
        if enforce_collateral and not mature:
            raise ValueError('collateral enforcement before maturity')
        history = [e.step for e in self.ledger.events if e.kind in SERVICE and e.reference==ident]
        last = max(history,default=r['opened_step'])
        if step <= last:
            raise ValueError('duplicate or retroactive facility service')
        p,i = r['principal_minor'],r['interest_minor']
        accrued = bounded((p*r['rate_bps']//10000)*(step-last),'facility accrued interest')
        i = bounded(i+accrued,'facility interest balance')
        reserve = self.cb._reserve(bank)
        available = self.ledger.position(reserve)['principal_minor']
        paid_interest = min(i,available)
        margin=0
        if maintain_coverage:
            collateral=self._collateral(bank,r['provenance'][len(PLEDGE):],step=step,opening=False)
            collateral_net=self._net(collateral)
            coverage=collateral_net*(10000-self.policy.haircut_bps)//10000
            margin=max(0,p-coverage)
        due=p if mature else margin
        paid_principal = min(due,available-paid_interest)
        i -= paid_interest; p -= paid_principal
        pairs = self._pair(ident,accrued,'interest')
        if accrued:
            pairs += [(equity(self.issuer,self.currency),-accrued),(equity(bank,self.currency),accrued)]
        pairs += self._pair(ident,-paid_interest,'interest')+self._pair(ident,-paid_principal)
        pairs += self._pair(reserve,-paid_interest-paid_principal)
        recovered=loss=li=lp=0; opened=[]; closed=[]
        if enforce_collateral and p+i:
            collateral=r['provenance'][len(PLEDGE):]
            c=self._collateral(bank,collateral,step=step,opening=False)
            # Do not silently extend an overdue collateral contract.
            # Until the ledger has an assignment schema for overdue claims,
            # leave its recoverable principal pledged and the facility delinquent.
            recovered=min(p+i,self._net(c)) if c['maturity_step']>step else 0
            if recovered:
                # Assignment of the unprovided portion only. Remaining allowance
                # and accrued coupon/interest stay with the original instrument.
                seizure=f'cbseized:{self.ledger.next_sequence}'
                replacement=Instrument(seizure,c['kind'],self.currency,self.issuer,c['debtor'],step,
                    c['maturity_step'],c['rate_bps'],c['priority'],provenance=collateral)
                opened.append(replacement)
                pairs += self._pair(collateral,-recovered)+self._pair(seizure,recovered)
                if recovered==c['principal_minor'] and not c['interest_minor']:
                    closed.append(collateral)
                ri=min(i,recovered); rp=recovered-ri
                pairs+=self._pair(ident,-ri,'interest')+self._pair(ident,-rp)
                i-=ri;p-=rp
            if authorize_loss and p+i and available==paid_interest+paid_principal and self._net(c)==recovered:
                deficit=max(0,accrued-self.ledger.sector_book(bank,self.currency)['equity_minor'])
                loss=min(p+i,deficit)
                if loss:
                    li=min(i,loss); lp=loss-li
                    pairs+=self._pair(ident,-li,'interest')+self._pair(ident,-lp)
                    pairs += [(equity(self.issuer,self.currency),loss),(equity(bank,self.currency),-loss)]
                    i-=li;p-=lp
        if p==i==0:
            closed.append(ident)
        event=None
        if any(n for _,n in pairs) or opened or closed:
            event=self._post(step,'cb_facility_resolution' if enforce_collateral else 'cb_facility_service',
                             ident,pairs,tuple(opened),tuple(closed))
        return dict(accrued=accrued,paid_interest=paid_interest,paid_principal=paid_principal,
                    recovered_collateral=recovered,issuer_loss=loss,loss_interest=li,loss_principal=lp,principal=p,interest=i,
                    delinquent=bool(mature and (p+i)),sequence=event.sequence if event else None,
                    **({'margin_call':margin,'uncovered_principal':max(0,p-(collateral_net-recovered)*(10000-self.policy.haircut_bps)//10000)} if maintain_coverage else {}))
