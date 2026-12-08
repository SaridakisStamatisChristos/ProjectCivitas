"""Funded Treasury bills and bounded outright central-bank market operations.

One minor currency unit of face is one quantity unit. Securities carry face
value (nominal book convention, not fair-value accounting). A secondary price
below/above par transfers the difference to seller/buyer equity explicitly.
New issues are at par against existing bank reserves credited to Treasury's
issuer account. Identified non-overdue bills and full coupon bond fragments can
trade; no implicit debt issue, cash injection, sale of encumbered loans, or
unfunded redemption. All legs are on one authoritative currency ledger.
"""
from dataclasses import dataclass
from civitas.monetary_ledger import Instrument, Posting, bounded, claim, equity, token

PREFIX='ombill:'
SERIES='omseries:'
from civitas.household_bills import KINDS as HOUSEHOLD_KINDS
KINDS=('omo_issue','omo_buy','omo_sell','omo_redeem')+HOUSEHOLD_KINDS+('omo_coupon_accrue','omo_coupon_service','omo_restructure','omo_bank_trade')


@dataclass(frozen=True)
class MarketPolicy:
    max_face_minor: int
    min_price_bps: int
    max_price_bps: int

    def __post_init__(self):
        bounded(self.max_face_minor,'Treasury face ceiling',1)
        bounded(self.min_price_bps,'minimum bill price',1,20000)
        bounded(self.max_price_bps,'maximum bill price',self.min_price_bps,20000)
        if not self.min_price_bps<=10000<=self.max_price_bps:
            raise ValueError('market price interval must include par')


class OpenMarket:
    def __init__(self,cb,treasury,policy):
        if type(policy) is not MarketPolicy:raise ValueError('explicit market policy required')
        t=cb._position(treasury,'treasury_deposit')
        if t['debtor']!=cb.issuer:raise ValueError('issuer Treasury account required')
        self.cb,self.treasury,self.policy=cb,treasury,policy
        self.ledger,self.currency,self.issuer=cb.ledger,cb.currency,cb.issuer
        self.owner=t['creditor']

    def active(self):
        return tuple(r for r in self.ledger.positions() if r['currency']==self.currency
                     and r['id'].startswith(PREFIX) and r['status']=='open')

    def _bill(self,ident):
        r=self.ledger.position(ident)
        if (not ident.startswith(PREFIX) or r['kind']!='bond' or r['currency']!=self.currency
                or r['status']!='open' or r['debtor']!=self.owner
                or not r['provenance'].startswith(SERIES)
                or self.ledger.entity_kind(r['creditor']) not in ('bank','central_bank')
                or self.ledger.entity_kind(r['creditor'])=='central_bank' and r['creditor']!=self.issuer):
            raise ValueError('ineligible Treasury bill')
        return r

    def _identity(self,ident):
        token(ident)
        if not ident.startswith(PREFIX):raise ValueError('bill namespace required')

    @staticmethod
    def _pair(ident,n):
        return [(claim(ident,'asset'),n),(claim(ident,'liability'),-n)]

    def _post(self,step,kind,ref,pairs,opened=(),closed=()):
        return self.ledger.transact(sequence=self.ledger.next_sequence,step=step,kind=kind,reference=ref,
                                    postings=tuple(Posting(a,n) for a,n in pairs if n),opened=opened,closed=closed)

    def issue(self,ident,bank,face,*,step,maturity,coupon_bps=0):
        self._identity(ident);bounded(step,'issue step');bounded(maturity,'bill maturity',step+1)
        bounded(face,'bill face',1);bounded(coupon_bps,'term coupon',0,10000)
        reserve=self.cb._reserve(bank)
        if self.ledger.position(reserve)['principal_minor']<face:
            raise ValueError('unfunded Treasury issue')
        if face+sum(x['principal_minor'] for x in self.active())>self.policy.max_face_minor:
            raise ValueError('Treasury face ceiling exceeded')
        bill=Instrument(ident,'bond',self.currency,bank,self.owner,step,maturity,rate_bps=coupon_bps,provenance=SERIES+ident)
        return self._post(step,'omo_issue',ident,self._pair(ident,face)+self._pair(reserve,-face)+self._pair(self.treasury,face),(bill,))

    def trade(self,source,destination,bank,face,price_bps,*,buy,step):
        """Buy from bank or sell from issuer; atomic partial claim transfer."""
        self._identity(destination);bounded(step,'trade step');bounded(face,'trade face',1)
        bounded(price_bps,'bill price',self.policy.min_price_bps,self.policy.max_price_bps)
        if type(buy) is not bool:raise ValueError('explicit market direction required')
        r=self._bill(source);reserve=self.cb._reserve(bank)
        seller,buyer=(bank,self.issuer) if buy else (self.issuer,bank)
        if r['creditor']!=seller or r['maturity_step']<=step or face>r['principal_minor'] or r['rate_bps'] and face!=r['principal_minor'] or r['interest_minor']:
            raise ValueError('bill ownership, maturity or quantity constraint')
        if any(x['id'].startswith('cbfacility:') and x['status']=='open' and x['provenance']=='pledge:'+source for x in self.ledger.positions()):
            raise ValueError('pledged bill cannot be transferred')
        cash=bounded(face*price_bps//10000,'settlement price',1)
        if not buy and cash>self.ledger.position(reserve)['principal_minor']:
            raise ValueError('unfunded market purchase by bank')
        new=Instrument(destination,'bond',self.currency,buyer,self.owner,step,r['maturity_step'],rate_bps=r['rate_bps'],priority=r['priority'],provenance=r['provenance'])
        pairs=self._pair(source,-face)+self._pair(destination,face)+self._pair(reserve,cash if buy else -cash)
        # Seller receives cash (or cancels reserve liability), loses face asset.
        pairs.extend([(equity(seller,self.currency),face-cash),(equity(buyer,self.currency),cash-face)])
        return self._post(step,'omo_buy' if buy else 'omo_sell',destination,pairs,(new,),
                          (source,) if face==r['principal_minor'] else ())

    def redeem(self,ident,*,step):
        """Pay only funded face at or after maturity; return None if unfunded."""
        bounded(step,'redemption step');r=self._bill(ident)
        if step<r['maturity_step'] or r['rate_bps']:raise ValueError('ordinary bill redemption requires zero coupon and maturity')
        face=r['principal_minor'];cash=min(face,self.ledger.position(self.treasury)['principal_minor'])
        if not cash:return None
        pairs=self._pair(ident,-cash)+self._pair(self.treasury,-cash)
        if r['creditor']!=self.issuer:pairs+=self._pair(self.cb._reserve(r['creditor']),cash)
        return self._post(step,'omo_redeem',ident,pairs,closed=(ident,) if cash==face else ())
