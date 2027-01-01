"""Discrete-time sequential economy; explicit order and conserved transactions.

Order each period: regenerate -> automation -> hire/pay wages -> produce ->
collect wage tax -> redistribute -> consume -> pay dividends -> reprice -> audit.
Markets are posted-price, budget constrained, with finite stock and rationing.
No issuance, mortality or reproduction. v0.2 adds optional physical capital, savings and bilateral credit.
"""
from __future__ import annotations
from dataclasses import dataclass, field, asdict
from copy import deepcopy
import math
from typing import Any
import numpy as np

from civitas.model import Scenario
from civitas.state import State
from civitas.numeric import (add_at, add_nonnegative, checked_i64, exact_sum,
                             exact_dot, floor_stock_fraction, floor_fraction)
from civitas.economy_costs import allocated_basis, checked_add_i64
from civitas.finance import CreditFlows, service_loans, available_credit, originate
from civitas.market_rules import expected_sales, updated_price, consumption_budget
from civitas.dividend_policy import creditor_protected_dividend
from civitas.firm_lifecycle import LifecycleFlows, close_insolvent, reenter


@dataclass
class Period:
    metrics: dict[str, Any]
    journal: dict[str, dict[str, int]]
    transactions: list[dict]
    # Separate trace: financial claim extinguishment is NOT a money transfer.
    noncash_transactions: list[dict] = field(default_factory=list)
    physical_transactions: list[dict] = field(default_factory=list)
    book_balance_report: dict[str, int] | None = None
    lifecycle_transactions: list[dict] = field(default_factory=list)
    firm_identity_transactions: list[dict] = field(default_factory=list)
    firm_period_ids: list[int | None] | None = None
    financial_transactions: list[dict] = field(default_factory=list)
    bank_transactions: list[dict] = field(default_factory=list)
    fiscal_transactions: list[dict] = field(default_factory=list)
    demographic_transactions: list[dict] = field(default_factory=list)
    education_transactions: list[dict] = field(default_factory=list)
    migration_transactions: list[dict] = field(default_factory=list)
    service_transactions: list[dict] = field(default_factory=list)
    governance_transactions: list[dict] = field(default_factory=list)
    technology_transactions: list[dict] = field(default_factory=list)
    social_transactions: list[dict] = field(default_factory=list)
    orchestration_events: list[dict] = field(default_factory=list)
    society_transactions: list[dict] = field(default_factory=list)
    monetary_transactions: list[dict] = field(default_factory=list)


class Simulation:
    def __init__(self, scenario: Scenario, *, state: State | None = None,
                 rng_state: dict | None = None, history_audit_every: int = 1,
                 audit_every: int = 1):
        """``history_audit_every``: quarters between full replays of the central-bank journal.

        The default replays it before and after every quarter. Each replay starts at genesis,
        so long experiments may use a larger interval and call ``verify_history`` at the end:
        that single replay covers every quarter. All other audits still run every quarter.

        ``audit_every``: quarters between full independent audits, for trying ideas quickly.
        Results are the same to the cent. In the quarters between, money, goods, loan and
        resource discrepancies are still measured and the ledger still rejects any unbalanced
        or unfunded payment, but nothing is replayed by the independent auditors, event digests
        are left out, and a rejected quarter cannot be undone: the simulation then refuses to
        continue. Evidence runs use the default.
        """
        if type(audit_every) is not int or audit_every < 1:
            raise ValueError("audit_every must be a positive integer")
        self.audit_every, self._audited, self._failed = audit_every, True, False
        if type(history_audit_every) is not int or history_audit_every < 1:
            raise ValueError("history_audit_every must be a positive integer")
        self.history_audit_every = history_audit_every
        scenario.validate()
        self.scenario = scenario
        self.rng = np.random.default_rng(scenario.seed)
        self.state = state if state is not None else self._initialize()
        from civitas.nominal_economy import enabled as nominal_enabled
        if state is None and nominal_enabled(scenario):self.state.nominal_history=[]
        if state is None and scenario.business_cycle_policy is not None:self.state.business_cycle_history=[]
        if state is None and scenario.monetary_regime=="endogenous_deposit_v1":
            from civitas.deposit_bridge import EngineDepositBridge
            self.state.trace_enabled=scenario.transaction_trace
            EngineDepositBridge.attach(self.state,scenario)
        if rng_state is not None:
            self.rng.bit_generator.state = rng_state
        self.state.validate_dimensions(scenario)
        # Access assignments are derived from immutable IDs, not fresh RNG draws.
        # All treatment arms therefore share identical agent/firm initial states,
        # RNG consumption and ownership draws when initialized from a snapshot.
        regions = scenario.market_regions
        self.household_regions = np.arange(len(self.state.household_cash), dtype=np.int64) % regions
        if scenario.household_region_assignment == "balanced_shuffle" and regions > 1:
            # A separate, explicitly seeded substream: never consume simulation RNG.
            # Shuffling labels retains precisely the same household count in each
            # region as the historical modulo assignment.
            allocation_rng = np.random.default_rng(
                np.random.SeedSequence([scenario.seed, scenario.region_assignment_seed, 20261113]))
            allocation_rng.shuffle(self.household_regions)
        if self.state.demography is not None:
            self.household_regions = np.asarray(self.state.demography.regions,dtype=np.int64)
        self.agent_regions = self.household_regions[self.state.household_of_agent]
        self.firm_regions = np.tile(np.arange(scenario.firms_per_sector, dtype=np.int64) % regions,
                                    len(scenario.sectors))
        self.state.trace_enabled = scenario.transaction_trace
        self.state.validate()

    def _initialize(self) -> State:
        c = self.scenario
        n = c.population
        h = (n + c.household_size - 1) // c.household_size
        ns = len(c.sectors)
        nf = ns * c.firms_per_sector
        owners: list[np.ndarray] = []
        # In capital-mode experiments, ownership sampling has its own RNG
        # substream. Changing ownership concentration then does NOT silently
        # change agent skills, participation or subsequent market random draws.
        # Capital-disabled v0.1 retains its original RNG consumption order.
        owner_rng = (np.random.default_rng(np.random.SeedSequence([c.seed, 918273]))
                     if c.capital_enabled else self.rng)
        from civitas.macro_closure import owner_pool
        pool = owner_pool(c, h)
        for _ in range(nf):
            k = min(h if pool is None else len(pool), max(1, round(h * c.ownership_fraction))) if h else 0
            owners.append(np.sort(owner_rng.choice(h if pool is None else pool, k, replace=False)).astype(np.int64))
        if c.macro_behaviour_policy is None:
            hh = np.full(h, c.initial_household_cash_cents, dtype=np.int64)
        else:
            from civitas.macro_behaviour import opening_household_cash
            hh = opening_household_cash(c, h)
        ff = np.full(nf, c.initial_firm_cash_cents, dtype=np.int64)
        by_sector=(c.macro_behaviour_policy or {}).get("opening_firm_cash_cents")
        if by_sector is not None:ff=np.repeat(np.array(by_sector,dtype=np.int64),c.firms_per_sector)
        initial_capital_basis = 0
        if c.capital_enabled and c.cost_basis_accounting_enabled:
            initial_quote = next(sec.price_cents for sec in c.sectors if sec.name == c.capital_input_sector)
            initial_capital_basis = c.initial_capital_units_per_firm * initial_quote
        from civitas.macro_closure import get as closure
        opening_treasury=closure(c,"opening_treasury_cents") or 0
        opening_foreign=closure(c,"foreign")["opening_cents"] if closure(c,"foreign") else None
        state = State(
            step=0,
            household_of_agent=np.arange(n, dtype=np.int64) // c.household_size,
            participation=self.rng.random(n) < c.labor_participation,
            skills=self.rng.uniform(0.75, 1.25, size=(n, ns)).astype(np.float64),
            household_cash=hh, household_savings=np.zeros(h, dtype=np.int64), firm_cash=ff, gov_cash=opening_treasury,
            firm_capital=np.full(nf, c.initial_capital_units_per_firm if c.capital_enabled else 0, dtype=np.int64),
            initial_capital_total=nf * (c.initial_capital_units_per_firm if c.capital_enabled else 0),
            inventory=np.zeros(nf, dtype=np.int64),
            firm_inventory_basis_cents=np.zeros(nf, dtype=np.int64),
            firm_capital_basis_cents=np.full(nf, initial_capital_basis, dtype=np.int64),
            household_loan_assets_cents=np.zeros(h, dtype=np.int64),
            firm_loan_liabilities_cents=np.zeros(nf, dtype=np.int64), loans=[],
            prices=np.array([sector.price_cents for sector in c.sectors for _ in range(c.firms_per_sector)], dtype=np.int64),
            resource=c.initial_resource,
            initial_total_money=exact_sum(hh) + exact_sum(ff) + opening_treasury + (opening_foreign or 0),
            foreign_cash=opening_foreign,
            initial_resource=c.initial_resource,
            firm_owner_households=tuple(owners),
            last_sales=np.zeros(nf, dtype=np.int64),
            last_unmet=np.zeros(ns, dtype=np.int64),
            last_employment=np.full(n, -1, dtype=np.int32),
            cumulative_output=np.zeros(ns, dtype=np.int64),
            cumulative_consumption=np.zeros(ns, dtype=np.int64),
            cumulative_capital_goods_converted=np.zeros(ns, dtype=np.int64),
        )
        opening_capital=(c.macro_behaviour_policy or {}).get("opening_capital_units")
        if opening_capital is not None:
            # Declared per-sector opening capital replaces the uniform scalar.
            quote=next(sec.price_cents for sec in c.sectors if sec.name==c.capital_input_sector)
            for k,units in enumerate(opening_capital):
                for f in range(k*c.firms_per_sector,(k+1)*c.firms_per_sector):
                    state.firm_capital[f]=units
                    if c.cost_basis_accounting_enabled:state.firm_capital_basis_cents[f]=units*quote
            state.initial_capital_total=int(state.firm_capital.sum())
        opening_stock=(c.macro_behaviour_policy or {}).get("opening_inventory_units")
        if opening_stock is not None:
            # Declared genesis endowment of finished goods: recorded as pre-genesis
            # output so every stock/flow identity holds, valued at opening quotes.
            for k,units in enumerate(opening_stock):
                for f in range(k*c.firms_per_sector,(k+1)*c.firms_per_sector):
                    state.inventory[f]=units
                    if c.cost_basis_accounting_enabled:state.firm_inventory_basis_cents[f]=units*c.sectors[k].price_cents
                state.cumulative_output[k]+=units*c.firms_per_sector
        if c.world_genesis is not None:
            # Independent substreams preserve legacy market RNG consumption.
            from civitas.world_genesis import apply_initialization
            apply_initialization(state, c)
        if c.production_network is not None:
            state.network_inputs_used=np.zeros(len(c.sectors),dtype=np.int64)
            if 'logistics' in c.production_network:
                from civitas.logistics import LogisticsState
                state.logistics=LogisticsState.empty(nf,len(c.sectors))
            if 'environment' in c.production_network:
                from civitas.environment import EnvironmentalContract,EnvironmentalState
                state.environment=EnvironmentalState.initial(EnvironmentalContract.from_scenario(c))
        if c.credit_interest_bps is not None:state.next_loan_id=0
        if c.public_budget is not None:state.public_assets={"capital_units":0,"capital_basis_cents":0,"workers":[]}
        if c.fiscal is not None:
            from civitas.fiscal import FiscalState
            state.fiscal=FiscalState.empty()
        if c.banking is not None:
            from civitas.banking import BankState
            state.bank=BankState.empty(h)
        from civitas.organizations import initial as initialize_organizations
        initialize_organizations(state,c)
        if c.firm_identity_mode == "legal_entity_v1":
            from civitas.firm_registry import FirmRegistry
            state.firm_registry = FirmRegistry.initial(state,c)
        if c.demography is not None:
            from civitas.demography import DemographicState
            regions=np.arange(h,dtype=np.int64)%c.market_regions
            if c.household_region_assignment=='balanced_shuffle' and c.market_regions>1:
                np.random.default_rng(np.random.SeedSequence([c.seed,c.region_assignment_seed,20261113])).shuffle(regions)
            if c.geography is not None and 'initial_regions' in c.geography:
                regions=c.geography['initial_regions']
            state.demography=DemographicState.initial(state,c,regions)
            state.participation[:]=[p and -b>=c.demography.get('adult_age_years',18)*c.demography.get('periods_per_year',12) for p,b in zip(state.demography.labor_preferences,state.demography.birth_steps)]
        if c.life_course is not None:
            from civitas.life_course import eligibility
            state.participation[:]=eligibility(state,c)
        if c.governance is not None:
            from civitas.governance import GovernanceState
            state.governance=GovernanceState.empty("organizations" in c.governance)
        if c.technology is not None:
            from civitas.technology import TechnologyState
            state.technology=TechnologyState.initial(c)
        if c.social is not None:
            from civitas.social import SocialState
            state.social=SocialState.initial(c)
        return state

    @property
    def automation(self) -> float:
        c = self.scenario
        extra = (c.automation_shock_increase if c.automation_shock_step is not None
                 and self.state.step >= c.automation_shock_step else 0.0)
        return c.automation_base + extra

    def step(self) -> Period:
        """Commit one complete period, or restore state and RNG on rejection.

        The engine is synchronous. Preserve the authoritative State object and
        its array references on rollback; prior returned Periods remain intact.
        """
        if self.history_audit_every > 1 and self.state.deposit_bridge is not None:
            self.state.deposit_bridge.ledger.__dict__['_lean_records'] = True  # replays read the journal without copying it
        state = self.state
        if self._failed:
            raise RuntimeError("a quarter failed without a saved copy to return to (audit_every > 1)")
        self._audited = state.step % self.audit_every == 0
        if self._audited:
            state.validate_dimensions(self.scenario, history=state.step % self.history_audit_every == 0)
            state.validate()
            before = deepcopy(state)
        rng_before = deepcopy(self.rng.bit_generator.state)
        try:
            from civitas.orchestration import PhaseTrace
            tracker=PhaseTrace(self.scenario,state.step)
            events=[]
            if state.demography is not None:
                from civitas.demography import advance
                from civitas.demography_audit import audit
                events=advance(state,self.scenario)
                audit(before,state,events,self.scenario)
                self.household_regions=np.asarray(state.demography.regions,dtype=np.int64)
                self.agent_regions=self.household_regions[state.household_of_agent]
            tracker.record('demography',state.demography is not None,events)
            migrations=[]
            if self.scenario.geography is not None:
                from civitas.geography import advance as migrate,audit as audit_migration
                opening=deepcopy(state)
                migrations=migrate(state,self.scenario)
                audit_migration(opening,state,migrations,self.scenario)
                self.household_regions=np.asarray(state.demography.regions,dtype=np.int64)
                self.agent_regions=self.household_regions[state.household_of_agent]
            tracker.record('migration',self.scenario.geography is not None,migrations)
            social=[]
            if state.social is not None:
                from civitas.social import advance as update_graph,audit as audit_graph
                opening=deepcopy(state);social=update_graph(state,self.scenario)
                audit_graph(opening,state,social,self.scenario)
            tracker.record('social',state.social is not None,social)
            governance=[]
            if self.scenario.governance is not None:
                from civitas.governance import advance as govern,audit as audit_governance
                opening=deepcopy(state)
                governance=govern(state,self.scenario)
                audit_governance(opening,state,governance,self.scenario)
            tracker.record('governance',self.scenario.governance is not None,governance)
            from civitas.policy import enabled as policy_enabled,advance as enact,audit as audit_enact,effective,audit_execution
            enactments=[];effective_scenario=self.scenario;policy_values={}
            if policy_enabled(self.scenario):
                opening=deepcopy(state)
                enactments=enact(state,self.scenario)
                audit_enact(opening,state,enactments,self.scenario)
                governance.extend(enactments)
                effective_scenario,policy_values=effective(state,self.scenario)
            tracker.record('enactment',policy_enabled(self.scenario),enactments)
            from civitas.organizations import enabled as org_enabled,advance as change_org,audit_transitions
            organization_events=[]
            if org_enabled(self.scenario):
                opening=deepcopy(state)
                organization_events=change_org(state,self.scenario)
                audit_transitions(opening,state,organization_events,self.scenario)
                governance.extend(organization_events)
            tracker.record('organizations',org_enabled(self.scenario),organization_events)
            education=[]
            if self.scenario.life_course is not None:
                from civitas.life_course import advance as educate,audit as audit_education
                opening=deepcopy(state)
                education=educate(state,self.scenario)
                audit_education(opening,state,education,self.scenario)
            tracker.record('education',self.scenario.life_course is not None,education)
            services=[]
            if self.scenario.public_services is not None:
                from civitas.public_services import advance as serve,audit as audit_services
                opening=deepcopy(state)
                services=serve(state,effective_scenario)
                audit_services(opening,state,services,effective_scenario)
            tracker.record('public_services',self.scenario.public_services is not None,services)
            technology=[]
            if state.technology is not None:
                from civitas.technology import advance as release_technology,audit as audit_technology
                opening=deepcopy(state)
                technology=release_technology(state,self.scenario)
                audit_technology(opening,state,technology,self.scenario)
            tracker.record('technology_release',state.technology is not None,technology)
            research_events=[]
            if state.technology is not None and state.technology.research is not None:
                from civitas.research_projects import advance as research,audit as audit_research
                opening=deepcopy(state);research_events=research(state,self.scenario)
                audit_research(opening,state,research_events,self.scenario)
                technology.extend(research_events)
            tracker.record('research',state.technology is not None and state.technology.research is not None,research_events)
            adoption_events=[]
            if state.technology is not None and state.technology.adoption is not None:
                from civitas.adoption import advance as adopt,audit as audit_adoption
                opening=deepcopy(state);adoption_events=adopt(state,self.scenario)
                audit_adoption(opening,state,adoption_events,self.scenario)
                technology.extend(adoption_events)
            tracker.record('adoption',state.technology is not None and state.technology.adoption is not None,adoption_events)
            period=self._step()
            tracker.core(period)
            if state.social is not None:
                from civitas.social import metrics as graph_metrics
                period.social_transactions=social+period.social_transactions
                period.metrics.update(graph_metrics(state,self.scenario))
                period.metrics.update(social_links_added=sum(x['status']=='added' for x in social),social_links_removed=sum(x['status']=='removed' for x in social),social_links_denied=sum(x['status']=='denied' for x in social))
                state.social.validate(state,self.scenario)
            if state.technology is not None:
                period.technology_transactions=technology
                period.metrics.update(technology_known=len(state.technology.available),technology_released=sum(e['kind']=='technology_release' and e['status']=='released' for e in technology),technology_release_denied=sum(e['kind']=='technology_release' and e['status']!='released' for e in technology))
                if state.technology.research is not None:
                    rs=[x for x in technology if x["kind"]=="research_attempt"]
                    period.metrics.update(research_successes=sum(x["status"]=="success" for x in rs),research_failures=sum(x["status"]=="failure" for x in rs),research_denied=sum(x["status"] not in ("success","failure") for x in rs),research_spending_cents=sum(x["cents"] for x in rs),research_workers=sum(len(x["workers"]) for x in rs),research_capital_services=sum(x["capital_units"] for x in rs),research_resource_units=sum(x["resource_units"] for x in rs))
                if state.technology.adoption is not None:
                    from civitas.adoption import active_techniques
                    starts=[x for x in technology if x["kind"]=="adoption_start"];finishes=[x for x in technology if x["kind"]=="adoption_finish"]
                    period.metrics.update(technology_adoptions_started=sum(x["status"]=="pending" for x in starts),technology_adoptions_denied=sum(x["status"]=="denied" for x in starts),technology_adoptions_completed=sum(x["status"]=="adopted" for x in finishes),technology_adoptions_cancelled=sum(x["status"]=="cancelled" for x in finishes),technology_active_adopters=len(active_techniques(state,state.step-1)),technology_training_workers=sum(len(x["training"]) for x in starts),technology_adoption_spending_cents=sum(x["cents"] for x in starts),technology_license_cents=sum(x["license_cents"] for x in starts))
                state.technology.validate(state,self.scenario)
            if policy_enabled(self.scenario):
                audit_execution(state,period,effective_scenario,policy_values)
                period.metrics.update(institution_policies_enacted=sum(x["status"]=="enacted" for x in enactments),institution_policies_rejected=sum(x["status"]=="rejected" for x in enactments),institution_projects_executed=sum(x["status"]=="executed" for x in enactments),institution_project_spending_cents=sum(x["cents"] for x in enactments),institution_project_resource_units=sum(x["resource_units"] for x in enactments),institution_project_service_units=sum(x["units"] for x in enactments),institution_effective_tax_rate_bps=policy_values.get("tax_rate_bps"),institution_effective_redistribution_bps=policy_values.get("redistribution_bps"))
            if state.governance is not None:
                period.governance_transactions=governance+period.governance_transactions
                period.metrics.update(institution_proposals_submitted=sum(e['kind']=='proposal' for e in governance),institution_proposals_rejected=sum(e['kind']=='proposal' and e['status']=='rejected' for e in governance))
                if any('voting' in p for p in self.scenario.governance['proposals']):
                    period.metrics.update(institution_elections=sum(e['kind']=='election' for e in governance),institution_votes=sum(e['turnout'] for e in governance if e['kind']=='election'),institution_eligible=sum(e['eligible'] for e in governance if e['kind']=='election'),institution_abstentions=sum(e['abstentions'] for e in governance if e['kind']=='election'))
            if self.scenario.public_services is not None:
                from civitas.public_services import metrics as service_metrics
                period.service_transactions=services
                period.metrics.update(service_metrics(services,self.scenario))
            if self.scenario.geography is not None:
                from civitas.geography import counts
                period.migration_transactions=migrations
                _,pop=counts(state,self.scenario)
                period.metrics.update(population_by_region={str(k):int(n) for k,n in enumerate(pop)},migration_people=sum(e['people'] for e in migrations if e['status']=='moved'),migration_denied=sum(e['status']!='moved' for e in migrations),migration_travel_cents=sum(e['cents'] for e in migrations),migration_resource_units=sum(e['resource_units'] for e in migrations))
            if self.scenario.life_course is not None:
                from civitas.life_course import cohort_skill_metrics
                period.metrics.update(cohort_skill_metrics(state,self.scenario))
                period.education_transactions=education
                period.metrics.update(education_completed=sum(e['status']=='completed' for e in education),education_unfunded=sum(e['status']=='unfunded' for e in education),education_capacity_denied=sum(e['status']=='capacity' for e in education),education_tuition_cents=sum(e['cents'] for e in education),mean_living_skill=float(state.skills[state.demography.alive()].mean()) if state.demography.alive().any() else None)
            if state.demography is not None:
                period.demographic_transactions=events
                period.metrics.update(state.demography.cohort_metrics(state.step,self.scenario))
                period.metrics.update(demography_births=sum(e['kind']=='birth' for e in events),demography_deaths=sum(e['kind']=='death' for e in events),demography_formations=sum(e['kind']=='formation' for e in events),demography_dissolutions=sum(e['kind']=='dissolution' for e in events),demography_estate_distributions_cents=sum(e['cents'] for e in events if e['kind']=='cash' and e['reason']=='estate_distribution'))
                state.validate_dimensions(self.scenario)
            if self.scenario.societies is not None:
                from civitas.societies import settle
                period.society_transactions,metrics=settle(state,self.scenario,period)
                period.metrics.update(metrics)
            period.orchestration_events=tracker.finish(state.step)
            return period
        except BaseException:
            if not self._audited:
                self._failed = True
                raise
            for name, saved in vars(before).items():
                current = getattr(state, name)
                if (isinstance(current, np.ndarray) and isinstance(saved, np.ndarray)
                        and current.shape == saved.shape and current.dtype == saved.dtype
                        and current.flags.writeable):
                    np.copyto(current, saved)
                else:
                    setattr(state, name, saved)
            self.rng.bit_generator.state = rng_before
            if state.demography is not None:
                self.household_regions=np.asarray(state.demography.regions,dtype=np.int64)
                self.agent_regions=self.household_regions[state.household_of_agent]
            raise

    def _step(self) -> Period:
        s = self.state
        from civitas.policy import effective
        c,policy_values=effective(s,self.scenario)
        catalog=None
        if c.commodity_catalog is not None:
            from civitas.commodities import CommodityCatalog
            catalog=CommodityCatalog.from_dict(c.commodity_catalog)
            opening_commodities=catalog.snapshot(s,c.firms_per_sector)
            opening_scrap=s.cumulative_inventory_liquidated.copy()
            opening_conversion=s.cumulative_capital_goods_converted.copy()
            opening_input_waste=list(s.logistics.wasted) if s.logistics is not None else [0]*len(c.sectors)
        # Capture only in opt-in trace mode; no hot-path array copies otherwise.
        monetary_start=s.deposit_bridge.ledger.next_sequence if s.deposit_bridge is not None else None
        if s.trace_enabled:
            opening_active = tuple(bool(v) for v in s.firm_active)
            opening_registry = deepcopy(s.firm_registry)
            from civitas.ledger_audit import capture_opening
            opening_ledger = capture_opening(s)
            from civitas.physical_audit import capture_physical_opening
            opening_physical = capture_physical_opening(s)
            from civitas.balance_sheet import capture_book_snapshot
            opening_book = capture_book_snapshot(s, c)
            if c.creditor_priority_rule == 'seniority_pro_rata_v1':
                from civitas.firm_claims_audit import capture_contracts
                opening_contracts = capture_contracts(s)
        from civitas.nominal_economy import opening_wages,opening_forecast,demand_scenario
        from civitas.portfolio import redemption_limits, contribution, can_purchase, credit_interest
        portfolio=c.portfolio_policy
        redemption=redemption_limits(s,portfolio) if portfolio is not None else None
        opening_redemption=tuple(redemption) if redemption is not None else None
        portfolio_liquidity_blocked=0
        nominal_history=s.nominal_history
        demand_config=demand_scenario(c,s.step)
        wage_offers=opening_wages(c,nominal_history)
        forecast=opening_forecast(c,nominal_history)
        funded_slots=[0]*len(s.firm_cash) if wage_offers is not None else None
        cycle_history=s.business_cycle_history
        cycle_rows={} if cycle_history is not None else None
        funded_unmet=[0]*len(s.firm_cash) if c.quote_policy is not None or cycle_rows is not None else None
        funded_demand=[]
        quote_decisions=None
        substitutions=[]
        policy_decision=None
        if c.central_bank_rule is not None:
            from civitas.monetary_rule import decision
            policy_decision=decision(c,s.step,s.deposit_bridge.policy_history)
        market_quotes=None
        if c.market_rate_policy is not None:
            from civitas.market_rates import quote_rows
            market_quotes=quote_rows(s,c)
        ns = len(c.sectors)
        nfirm_sector = c.firms_per_sector
        nf = ns * nfirm_sector
        H = len(s.household_cash)
        peer_offers={};peer_events=[]
        if s.social is not None:
            from civitas.social import referrals,audit_referrals
            peer_offers=referrals(s,c);audit_referrals(s,c,peer_offers)
        active_ids=s.active_households()
        active_mask=np.zeros(H,dtype=bool);active_mask[active_ids]=True
        active_H=len(active_ids)
        live_n=c.population if s.demography is None else int(s.demography.alive().sum())
        needs=None
        if c.life_course is not None:
            from civitas.life_course import demand
            needs=demand(s,c)
        expected_demand=[active_H*q.demand_probability if needs is None else float(needs[k].sum()) for k,q in enumerate(demand_config.sectors)]
        from civitas.production_network import ProductionNetwork, Procurement, procure
        network=ProductionNetwork.from_scenario(c) if c.production_network is not None else None
        procurement=Procurement.empty(nf,ns)
        from civitas import foreign,macro_closure
        unfilled_orders=[] if macro_closure.get(c,"unfilled_orders_signal") else None
        payout_decisions=[] if macro_closure.get(c,"payout") else None
        planning_baseline=(c.macro_behaviour_policy or {}).get("planning_baseline_units")
        if planning_baseline is not None:
            expected_demand=[float(x) for x in planning_baseline]
        network_forecast=(network.forecasts(demand_config,active_H,s,base_units=planning_baseline) if network else None)
        unit_fee=macro_closure.unit_fee(c,s.step)
        closure_opening_cash=[int(x) for x in s.firm_cash]
        closure_opening_banks=s.deposit_bridge.bank_books() if macro_closure.get(c,"bank_payout") else None
        opening_distributions=[0]*nf
        s.journal = {}
        s.transaction_events = []
        s.noncash_events = []
        s.physical_events = []
        s.lifecycle_events = []
        s.firm_identity_events = []
        s.financial_events = []
        s.bank_events = []
        s.fiscal_events = []
        macro = None
        if c.integrated_macro_version is not None:
            from civitas.macro_chronology import MacroChronology
            macro = MacroChronology(s, c, opening_book, digests=self._audited)
        def macro_mark(phase):
            if macro is not None:
                macro.mark(phase)
        wages = np.zeros(H, dtype=np.int64)
        household_income = np.zeros(H, dtype=np.int64)
        household_taxes = np.zeros(H, dtype=np.int64)
        household_transfers = np.zeros(H, dtype=np.int64)
        household_dividends = np.zeros(H, dtype=np.int64)
        household_purchase_spending = np.zeros(H, dtype=np.int64)
        household_opening_assets = s.household_cash.astype(object) + s.household_savings
        household_opening_claims = s.household_loan_assets_cents.copy()
        firm_opening_cash = s.firm_cash.copy()
        firm_opening_debt = s.firm_loan_liabilities_cents.copy()
        opening_h_interest,opening_f_interest=s.interest_balances()
        from civitas.banking import BankConfig,BankFlows,start_period,resolve,finish_period,metrics as bank_metrics
        bank_config=BankConfig.from_dict(c.banking) if c.banking is not None else None
        bank_flows=BankFlows.empty(H)
        from civitas.fiscal import FiscalConfig,FiscalFlows,start_period as fiscal_start,distribute as fiscal_distribute,metrics as fiscal_metrics
        fiscal_config=FiscalConfig.from_dict(c.fiscal) if c.fiscal is not None else None
        fiscal_flows=FiscalFlows.empty(H)
        government_opening_cash=s.gov_cash
        foreign_opening_cash=s.foreign_cash
        if c.cost_basis_accounting_enabled:
            firm_opening_book_equity = (s.firm_cash.astype(object) +
                                        s.firm_inventory_basis_cents.astype(object) +
                                        s.firm_capital_basis_cents.astype(object) -
                                        s.firm_loan_liabilities_cents.astype(object) +
                                        np.array([s.input_basis(f) for f in range(nf)],dtype=object)-np.array(opening_f_interest,dtype=object))
        credit_flows = CreditFlows.empty(s)
        lifecycle_flows = LifecycleFlows.empty(s)
        if fiscal_config is not None:fiscal_start(s,fiscal_config,fiscal_flows)
        macro_mark("fiscal_opening")
        if c.firm_lifecycle_enabled and c.firm_reentry_enabled:
            reenter(s, contribution_cents=c.firm_reentry_contribution_cents,
                    flows=lifecycle_flows,scenario=c)
        macro_mark("firm_entry")
        if bank_config is not None:start_period(s,bank_config,bank_flows)
        macro_mark("bank_funding")
        if c.credit_enabled:
            service_loans(s, repayment_fraction=c.credit_repayment_fraction,
                          term=c.credit_term_periods,
                          reserve_cents=c.credit_firm_cash_reserve_cents,
                          flows=credit_flows,priority_rule=c.creditor_priority_rule,scenario=c,bank_config=bank_config,quotes=market_quotes)
        if bank_config is not None:resolve(s,bank_flows,'service')
        if s.step==0 and macro_closure.get(c,"opening_credit"):
            loans,transfers=macro_closure.opening_settlement(c,[int(x) for x in s.firm_cash])
            for f,n in enumerate(loans):
                if n:
                    rate=c.credit_rate_at(s.step) if market_quotes is None else market_quotes[s.deposit_bridge.credit_bank(f"firm:{s.deposit_bridge.firm_ids[f]}")]["rate_bps"]
                    for term,part in macro_closure.opening_tranches(c,n):
                        originate(s,f,part,np.zeros(H,dtype=np.int64),credit_flows,rate_bps=rate,term_periods=term,bank_config=bank_config)
            for f,h,n in transfers:
                s.transfer("firm",f,"household",h,n,"firm_opening_distribution")
                opening_distributions[f]+=n;bank_flows.household_cash_delta[h]+=n
        macro_mark("debt_service")
        if network is not None and network.logistics is not None:
            from civitas.logistics import begin_period
            begin_period(s,network.logistics,procurement)
        if network is not None and network.environment is not None:
            from civitas.environment import begin_environment
            opening_environment=s.environment.to_dict()
            begin_environment(s,network.environment)
        macro_mark("physical_opening")
        firm_consumption_cogs = np.zeros(nf, dtype=np.int64)
        firm_capital_goods_cogs = np.zeros(nf, dtype=np.int64)
        firm_uncapitalized_labor_cost = np.zeros(nf, dtype=np.int64)
        firm_book_depreciation_cost = np.zeros(nf, dtype=np.int64)
        capital_sale_revenues = np.zeros(nf, dtype=np.int64)
        capital_purchase_spending = np.zeros(nf, dtype=np.int64)
        firm_dividend_payments = np.array(opening_distributions, dtype=np.int64)
        capital_depreciation_losses = np.zeros(nf, dtype=np.int64)
        sale_revenues = np.zeros(nf, dtype=np.int64)
        firm_wages = np.zeros(nf, dtype=np.int64)
        firm_resource_fees = np.zeros(nf, dtype=np.int64)
        production = np.zeros(nf, dtype=np.int64)
        sold = np.zeros(nf, dtype=np.int64)
        stock_unmet = np.zeros(ns, dtype=np.int64)
        budget_unmet = np.zeros(ns, dtype=np.int64)
        # Attempts that fail despite an accessible but unquoted stocked seller.
        # This is a synthetic information-friction diagnostic, not welfare loss.
        missed_quote_opportunities = np.zeros(ns, dtype=np.int64)
        automation = self.automation
        # Capital depreciates before production; fractional small-unit losses
        # round down independently each period (declared coarse model rule).
        capital_depreciated = 0
        if c.capital_enabled:
            losses = floor_stock_fraction(s.firm_capital, c.capital_depreciation_rate)
            if c.cost_basis_accounting_enabled:
                for f in range(nf):
                    loss = int(losses[f])
                    removed = allocated_basis(stock_units=int(s.firm_capital[f]),
                                              stock_cost_cents=int(s.firm_capital_basis_cents[f]),
                                              withdrawn_units=loss)
                    s.firm_capital_basis_cents[f] -= removed
                    firm_book_depreciation_cost[f] = removed
            if s.trace_enabled:
                for f, loss in enumerate(losses):
                    if loss:
                        s.physical_events.append({"kind": "depreciate", "firm": f, "units": int(loss),
                                                  "basis_cents": int(firm_book_depreciation_cost[f])})
            s.firm_capital -= losses
            capital_depreciation_losses = losses
            capital_depreciated = exact_sum(losses)
            s.cumulative_capital_depreciated = checked_i64(s.cumulative_capital_depreciated + capital_depreciated, nonnegative=True, label="cumulative_capital_depreciated")
        # Logistic restoration. Depleted stock of zero is an absorbing state.
        if c.resource_capacity:
            regenerated = min(c.resource_capacity - s.resource,
                              math.floor(c.regeneration_rate * s.resource * (1 - s.resource / c.resource_capacity)))
        else:
            regenerated = 0
        if s.trace_enabled and regenerated:
            s.physical_events.append({"kind": "regenerate", "units": int(regenerated)})
        s.resource += regenerated
        s.cumulative_resource_regenerated = checked_i64(s.cumulative_resource_regenerated + regenerated, nonnegative=True, label="cumulative_resource_regenerated")

        macro_mark("depreciation_and_renewal")
        # Hiring is explicitly sequential, rotating the firm priority each step.
        # No agent can be hired twice.  Firm cash limits wage offers.
        s.last_employment.fill(-1)
        candidate = s.participation.copy()
        from civitas.research_projects import reservations
        research_workers,research_capital=reservations(s,s.step)
        from civitas.adoption import training_workers
        learning_workers=training_workers(s,s.step)
        if research_workers or learning_workers:candidate[sorted(research_workers|learning_workers)]=False
        from civitas.deployment import enabled as deployment_enabled,slot_technique,entry_allowed,recipe as select_recipe,resource_intensity,labor_multiplier,audit_output
        tech_profiles=[slot_technique(s,c,f) for f in range(nf)] if deployment_enabled(c) else [None]*nf
        if deployment_enabled(c) and network is not None:network_forecast=network.forecasts(demand_config,active_H,s)
        supply_caps=None
        if c.crisis_protocol is not None:
            from civitas.crisis_protocol import caps_at
            supply_caps=caps_at(c,s.step)
        desired_output = np.zeros(nf, dtype=np.int64)
        labor_potential = np.zeros(nf, dtype=np.int64)
        for offset in range(nf):
            f = (s.step + offset) % nf
            sec = f // nfirm_sector
            sector = c.sectors[sec]
            if not bool(s.firm_active[f]):
                continue
            tech=tech_profiles[f]
            if not entry_allowed(c,f,tech):continue
            expected = expected_sales(
                rule=c.hiring_expectation_rule, period=s.step,
                sector_household_demand=expected_demand[sec] / nfirm_sector,
                firm_last_sales=int(s.last_sales[f]),
                sector_last_unmet_per_firm=int(s.last_unmet[sec]) / nfirm_sector,
            )
            if network is not None:
                # The added order forecast is bounded; the existing target uses
                # only actual inventory and demand signals, never virtual stock.
                expected=max(expected,expected_demand[sec]/nfirm_sector+
                             network_forecast[sec]/nfirm_sector)
            target = math.ceil(expected * (1 + c.output_inventory_buffer))
            need = max(0, target - int(s.inventory[f]))
            if network is not None:
                need=min(need,select_recipe(c,network,f,tech).capacity_units)
            elif tech is not None:need=min(need,tech["capacity_units"])
            if supply_caps is not None:need=min(need,supply_caps[sec])
            if cycle_rows is not None:
                from civitas.business_cycle import plan,baseline_units
                base=expected_demand[sec]/nfirm_sector+(network_forecast[sec]/nfirm_sector if network is not None else 0)
                recipe_limit=select_recipe(c,network,f,tech).capacity_units if network is not None else (tech['capacity_units'] if tech is not None else 2**63-1)
                if supply_caps is not None:recipe_limit=min(recipe_limit,supply_caps[sec])
                row=plan(c.business_cycle_policy,cycle_history,f,s.firm_registry.active_id(f),
                         baseline_units(base,c.business_cycle_policy['forecast_cap_units']),int(s.inventory[f]),
                         max(0,int(s.firm_capital[f])-research_capital.get(f,0))*c.capital_output_per_unit,recipe_limit,c,dict(enumerate(s.firm_registry.active_ids)))
                cycle_rows[str(f)]=row
                need=row['desired_output']
            desired_output[f] = need
            if (c.macro_behaviour_policy or {}).get("input_aware_hiring"):
                from civitas.macro_behaviour import feasible_input_units
                sourceable=feasible_input_units(c,s,f,cycle_history or [])
                if sourceable is not None:need=min(need,sourceable)
            if c.capital_enabled:
                cap=max(0,int(s.firm_capital[f])-research_capital.get(f,0))
                if tech is not None and cap<tech["capital_min_units"]:continue
                need = min(need, cap * c.capital_output_per_unit)
            if not need:
                continue
            expected_units_per_worker = labor_multiplier(c,f,tech,automation)*macro_closure.productivity(c,s.step)*macro_closure.efficiency(c,s,f)
            wage=sector.wage_cents if wage_offers is None else wage_offers[f]
            slots=math.ceil(need / expected_units_per_worker)
            if cycle_rows is not None:
                slots=min(slots,cycle_rows[str(f)]['worker_ceiling'])
                from civitas.business_cycle import previous
                slots=macro_closure.kept_staff(c,previous(cycle_history,f,s.firm_registry.active_id(f)),slots)
            payroll_cash=macro_closure.spendable_on_wages(c,s,f,network,int(s.firm_cash[f]),expected_units_per_worker,wage)
            if funded_slots is not None:
                funded_slots[f]=min(slots,payroll_cash//wage) if wage else slots
            worker_count = min(exact_sum(candidate),
                               slots,
                               payroll_cash // wage if wage else exact_sum(candidate))
            if worker_count <= 0:
                continue
            available = np.flatnonzero(candidate)
            if c.restrict_labor_hiring:
                available = available[self.agent_regions[available] == self.firm_regions[f]]
            if tech is not None:available=available[s.skills[available,sec]*10000>=tech["skill_floor_bps"]]
            if wage_offers is not None:
                from civitas.nominal_economy import reservation
                # Reservation wages depend only on (policy, skill); skills do not
                # change during hiring, so compute each sector's vector once per period.
                cache=self.__dict__.setdefault('_reservation_cache',{})
                key=(s.step,sec,id(s.skills))
                if key not in cache:
                    cache.clear()
                    cache[key]=np.array([reservation(c.wage_policy,x) for x in s.skills[:,sec]],dtype=np.int64)
                available=available[wage>=cache[key][available]].astype(np.int64)
            ranked = available[np.argsort(-s.skills[available, sec], kind="stable")]
            from civitas.payroll_settlement import affordable_workers
            selected = affordable_workers(s,f,ranked,worker_count,wage)
            candidate[selected] = False
            s.last_employment[selected] = f
            if wage:
                indices, counts = np.unique(s.household_of_agent[selected], return_counts=True)
                for hh, count in zip(indices, counts):
                    amount = int(count) * wage
                    s.transfer("firm", f, "household", int(hh), amount, "wages")
                    add_at(wages, hh, amount)
                    add_at(household_income, hh, amount)
                    add_at(firm_wages, f, amount)
            # Productivity depends on actual hired workers' heterogeneous skills.
            labor_potential[f] = min(need, math.floor(float(s.skills[selected, sec].sum()) * expected_units_per_worker))

        macro_mark("labor_and_payroll")
        # Resource scarcity: proportional preliminary shares, followed by stable
        # rotating residual allocation. No firm can extract more than exists.
        resource_cost = np.array([resource_intensity(c,f,tech_profiles[f]) for f in range(nf)], dtype=np.int64)
        if unit_fee:
            for f in range(nf):
                fee_per_good = (int(resource_cost[f]) *
                                unit_fee)
                if fee_per_good:labor_potential[f] = min(int(labor_potential[f]),
                                         int(s.firm_cash[f]) // fee_per_good)
        requested = exact_dot(labor_potential, resource_cost)
        if requested <= s.resource:
            production[:] = labor_potential
        elif requested > 0:
            ratio = s.resource / requested
            if requested > (1 << 53) - 1:
                production[:] = [int(x) * s.resource // requested for x in labor_potential]
            else:
                production[:] = np.floor(labor_potential * ratio).astype(np.int64)
            production[resource_cost==0]=labor_potential[resource_cost==0]
            remaining = s.resource - exact_dot(production, resource_cost)
            if remaining < 0:
                raise AssertionError("preliminary resource allocation exceeds available stock")
            while remaining > 0:
                changed = False
                for j in range(nf):
                    f = (s.step + j) % nf
                    if production[f] < labor_potential[f] and remaining >= resource_cost[f]:
                        add_at(production, f, 1)
                        remaining -= int(resource_cost[f])
                        changed = True
                if not changed:
                    break
        if network is not None:
            if network.environment is not None:
                from civitas.environment import constrain_environment
                constrain_environment(s,c,network.environment,production)
            if network.logistics is not None:
                from civitas.logistics import procure_buffered
                procure_buffered(s,c,network,production,procurement)
            else:
                procure(s,c,network,production,procurement,unfilled_orders)
        if network is not None and network.environment is not None:
            from civitas.environment import finalize_environment
            finalize_environment(s,c,network.environment,production)
        audit_output(s,c,production,automation)
        used_resource = exact_dot(production, resource_cost)
        s.resource -= used_resource
        s.cumulative_resource_extracted = checked_i64(s.cumulative_resource_extracted + used_resource, nonnegative=True, label="cumulative_resource_extracted")
        if unit_fee:
            for f in range(nf):
                amount = (int(production[f]) * int(resource_cost[f]) *
                          unit_fee)
                if amount:
                    s.transfer("firm", f, "government", 0, amount, "resource_fee")
                    firm_resource_fees[f] = amount
        resource_fees_paid=exact_sum(firm_resource_fees)
        # Imported inputs are paid like the fee and join it in unit costs.
        import_unit=foreign.import_cost(c,s.step);imports_paid=0
        if import_unit:
            for f in range(nf):
                amount=int(production[f])*int(resource_cost[f])*import_unit
                if amount:
                    s.transfer("firm",f,"foreign",0,amount,"import_payment")
                    add_at(firm_resource_fees,f,amount);imports_paid+=amount
        if c.cost_basis_accounting_enabled:
            for f in range(nf):
                if production[f] > 0:
                    s.firm_inventory_basis_cents[f] = checked_add_i64(
                        int(s.firm_inventory_basis_cents[f]),
                        int(firm_wages[f]) + int(firm_resource_fees[f]) + int(procurement.input_cost[f]))
                else:
                    firm_uncapitalized_labor_cost[f] = firm_wages[f]
        if s.trace_enabled:
            for f, count in enumerate(production):
                if count:
                    s.physical_events.append({"kind": "manufacture", "firm": f, "units": int(count),
                                               "resource_units": int(count) * int(resource_cost[f]),
                                               "basis_cents": (int(firm_wages[f]) + int(firm_resource_fees[f]) + int(procurement.input_cost[f])
                                                               if c.cost_basis_accounting_enabled else 0)})
        add_nonnegative(s.inventory, production)
        for k in range(ns):
            add_at(s.cumulative_output, k, exact_sum(production[k * nfirm_sector:(k + 1) * nfirm_sector]))

        macro_mark("production_and_procurement")
        public_payroll=None
        if c.public_budget is not None:
            from civitas.public_budget import payroll
            public_payroll=payroll(s,c,wages,household_income)
            macro_mark("government_payroll")
        # Labor-income taxes follow payroll. Government starts with zero money.
        tax_revenue = insurance_revenue = tax_assessed = 0
        tax_rows=None
        if c.tax_policy is not None:
            from civitas.tax_policy import collect
            tax_rows,tax_revenue,insurance_revenue=collect(s,c,wages,household_taxes)
            tax_assessed=sum(r['tax_due'] for r in tax_rows)
        else:
            for h in np.flatnonzero(wages):
                tax = (int(wages[h])*policy_values["tax_rate_bps"]//10000 if "tax_rate_bps" in policy_values else floor_fraction(int(wages[h]), c.tax_rate))
                tax_assessed+=tax
                if c.public_budget is not None:tax=min(tax,s.deposit_bridge.payment_bound(s,'household',int(h),'government',0))
                if tax:
                    s.transfer("household", int(h), "government", 0, tax, "wage_tax")
                    tax_revenue += tax
                    add_at(household_taxes, h, tax)
        transfer_spending = ordinary_transfer_budget = 0
        if active_H and tax_revenue and policy_values.get("transfer_recipient_bps",1)>0:
            debt_cut=macro_closure.debt_correction(c,s)
            budget = (tax_revenue*policy_values["redistribution_bps"]//10000 if "redistribution_bps" in policy_values else floor_fraction(tax_revenue, c.redistribution_share))
            budget = max(0,max(0,budget-debt_cut)+macro_closure.support(c,s.step))
            eligible = ((active_H*policy_values["transfer_recipient_bps"]+9999)//10000 if "transfer_recipient_bps" in policy_values else max(1, math.ceil(active_H * c.transfer_recipient_fraction)))
            # Bottom ranked households by gross wage, stable household-ID tie-break.
            recipients = active_ids[np.argsort(wages[active_ids], kind="stable")[:eligible]]
            ordinary_transfer_budget=budget
            base, remainder = divmod(budget, eligible)
            for j, h in enumerate(recipients):
                amount = base + (1 if j < remainder else 0)
                if c.public_budget is not None:amount=min(amount,s.deposit_bridge.payment_bound(s,'government',0,'household',int(h)),2**63-1-int(household_income[h]),2**63-1-int(household_transfers[h]))
                if amount:
                    s.transfer("government", 0, "household", int(h), amount, "transfer")
                    transfer_spending += amount
                    add_at(household_income, h, amount)
                    add_at(household_transfers, h, amount)

        benefit_paid=0;benefit_rows=None
        if c.tax_policy is not None:
            from civitas.tax_policy import benefits
            benefit_rows,benefit_paid=benefits(s,c,household_transfers,household_income)
        if fiscal_config is not None:fiscal_distribute(s,fiscal_config,fiscal_flows,household_transfers,household_income)
        macro_mark("fiscal_redistribution")
        reserve_blocked = 0
        # Period draws are fixed-shape for every sector, independent of stock.
        # Unaffordable attempted demands are NOT counted as stock shortages.
        nominal_draws=None
        if c.expectation_policy is not None and c.expectation_policy['substitution_pairs']:
            from civitas.nominal_economy import substitute
            nominal_draws=[((self.rng.random(H)<(sector.demand_probability if needs is None else needs[k]))&active_mask,
                            self.rng.random(H)<c.buyer_cheapest_probability,self.rng.permutation(H)) for k,sector in enumerate(demand_config.sectors)]
            substitutions=substitute(c,s,nominal_draws)
        behaviour=(c.macro_behaviour_policy or {}).get("consumption")
        if behaviour is not None:
            from civitas.macro_closure import budget_income
            from civitas.macro_behaviour import budgets as behaviour_budgets, planned_units, purchase_order
            behaviour_budget,behaviour_from_income,behaviour_from_wealth=behaviour_budgets(c,s,budget_income(c,s,household_income,household_taxes))
            behaviour_remaining=behaviour_budget.copy()
        for k, sector in enumerate(c.sectors):
            would_buy = ((self.rng.random(H) < (demand_config.sectors[k].demand_probability if needs is None else needs[k])) & active_mask) if nominal_draws is None else nominal_draws[k][0]
            prefers_cheapest = (self.rng.random(H) < c.buyer_cheapest_probability) if nominal_draws is None else nominal_draws[k][1]
            # Draw permutation even for deterministic order: same RNG consumption
            # across treatment arms isolates order without shifting future draws.
            randomized_order = self.rng.permutation(H) if nominal_draws is None else nominal_draws[k][2]
            order = randomized_order if c.rationing_order_rule == "random" else range(H)
            if behaviour is not None:
                # Same RNG draws as above (stream positions unchanged); demand now
                # comes from income- and wealth-based budgets, one unit per round.
                quotes=[int(s.prices[f]) for f in range(k*nfirm_sector,(k+1)*nfirm_sector) if bool(s.firm_active[f])]
                from civitas.macro_behaviour import tolerance as behaviour_tolerance
                behaviour_slack=behaviour_tolerance(min(quotes) if quotes else None,c)
                planned=planned_units(c,behaviour_budget if macro_closure.get(c,"homes_apart") else behaviour_remaining,k,min(quotes) if quotes else None)*active_mask
                would_buy=planned>0
                basket=macro_closure.basket(c)
                order=purchase_order(order,-(-planned//basket))
                wanted=planned.copy()
            sector_ids = [f for f in range(k * nfirm_sector, (k + 1) * nfirm_sector)
                          if bool(s.firm_active[f])]
            # Price lists are local only when household-to-firm access is gated.
            # The unconstrained path is unchanged from previous releases.
            from civitas.societies import allowed as exchange_allowed
            market_sellers = ({r: [f for f in sector_ids
                                  if (not c.restrict_household_sales or self.firm_regions[f] == r)
                                  and exchange_allowed(c,"trade",self.firm_regions[f],r,s.step)]
                               for r in range(c.market_regions)}
                              if c.restrict_household_sales or c.societies is not None else None)
            global_by_price = sorted(sector_ids, key=lambda f: (int(s.prices[f]), (f + s.step) % nf))
            regional_by_price = ({r: sorted(firms, key=lambda f: (int(s.prices[f]), (f + s.step) % nf))
                                  for r, firms in market_sellers.items()}
                                 if market_sellers is not None else None)
            reserved=macro_closure.public_reservation(c,s,k,sum(map(int,planned)) if behaviour is not None else int(np.count_nonzero(would_buy)))
            for h in order:
                if not would_buy[h]:
                    continue
                if market_sellers is None:
                    ids = sector_ids
                    by_price = global_by_price
                else:
                    region = int(self.household_regions[h])
                    ids = market_sellers[region]
                    by_price = regional_by_price[region]
                if not ids:
                    add_at(stock_unmet, k, 1)
                    continue
                # Search information is distinct from legal access: in the
                # two-quote arm, households can trade with only two observed
                # sellers per sector/period. This quote set is deterministic,
                # computed from IDs/step, and consumes no shared RNG draws.
                eligible_ids = ids
                if c.buyer_price_information == "two_quotes" and len(ids) > 2:
                    first = (int(h) * 13007 + int(s.step) * 107 + k * 29) % len(ids)
                    ids = [ids[first], ids[(first + 1) % len(ids)]]
                    offer=peer_offers.get((int(h),k))
                    if offer is not None and offer[2] in eligible_ids and offer[2] not in ids:
                        recipient,source,referred=offer
                        displaced=ids[1];ids[1]=referred
                        peer_events.append(dict(kind='peer_quote',household=int(h),sector=sector.name,recipient=recipient,source=source,firm=referred,replaced_firm=displaced,quote_cents=int(s.prices[referred]),observed_period=s.step))
                    by_price = sorted(ids, key=lambda f: (int(s.prices[f]), (f + s.step) % nf))
                emergency_access = (c.household_savings_rate > 0 and
                                    c.savings_emergency_food_enabled and
                                    sector.name == c.savings_essential_sector)
                accessible_savings=int(s.household_savings[h])
                if portfolio is not None:
                    emergency_access=sector.name==c.savings_essential_sector
                    accessible_savings=min(accessible_savings,redemption[h])
                purchasing_power = (int(s.household_cash[h]) +
                                    (accessible_savings if emergency_access else 0))
                if c.discretionary_cash_reserve_cents:
                    original_power = purchasing_power
                    purchasing_power = consumption_budget(int(s.household_cash[h]), accessible_savings,
                        essential=sector.name == c.savings_essential_sector,
                        emergency_access=emergency_access,reserve_cents=c.discretionary_cash_reserve_cents)
                    if all(int(s.prices[f]) > purchasing_power for f in ids) and any(
                            int(s.prices[f]) <= original_power for f in ids):
                        reserve_blocked += 1
                if behaviour is not None:
                    purchasing_power=max(0,min(purchasing_power,int(behaviour_remaining[h])+behaviour_slack))
                if all(int(s.prices[f]) > purchasing_power for f in ids):
                    add_at(budget_unmet, k, 1)
                    if len(eligible_ids) > len(ids) and any(
                        int(s.inventory[f]) > 0 and int(s.prices[f]) <= purchasing_power
                        for f in eligible_ids if f not in ids
                    ):
                        add_at(missed_quote_opportunities, k, 1)
                    continue
                favorite = ids[(int(h) + s.step) % len(ids)]
                if c.buyer_seller_rule == "cheapest":
                    candidates = by_price
                elif c.buyer_seller_rule == "favorite":
                    candidates = [favorite] + [f for f in by_price if f != favorite]
                else:
                    candidates = (by_price if prefers_cheapest[h] else
                                  [favorite] + [f for f in by_price if f != favorite])
                ranked=macro_closure.rank_sellers(c,s,ids,reserved,sold)
                if ranked is not None:candidates=ranked
                bought = False
                # One visit buys one unit, or up to one declared basket, possibly from several sellers.
                want=1 if behaviour is None else int(min(basket,wanted[h]))
                if behaviour is not None:wanted[h]-=want
                settlement_blocked=False
                for f in candidates:
                    price = int(s.prices[f])
                    if s.inventory[f] > reserved.get(f,0) and purchasing_power >= price:
                        n=min(want,int(s.inventory[f])-reserved.get(f,0),purchasing_power//price)
                        value=n*price
                        shortfall = max(0, value - int(s.household_cash[h]))
                        if s.deposit_bridge is not None and s.deposit_bridge.network is not None and not can_purchase(s,int(h),f,value,shortfall):
                            settlement_blocked=True
                            continue
                        if shortfall:
                            if not emergency_access:
                                raise AssertionError("inaccessible saving funded consumer purchase")
                            s.transfer("savings", int(h), "household", int(h), shortfall, "savings_withdrawal")
                            if redemption is not None:redemption[h]-=shortfall
                            purchasing_power = int(s.household_cash[h])
                        s.transfer("household", int(h), "firm", f, value, "sale")
                        purchasing_power-=value
                        add_at(household_purchase_spending, h, value)
                        if behaviour is not None:behaviour_remaining[h]-=value
                        taken = 0
                        if c.cost_basis_accounting_enabled:
                            taken = allocated_basis(stock_units=int(s.inventory[f]),
                                                    stock_cost_cents=int(s.firm_inventory_basis_cents[f]),
                                                    withdrawn_units=n)
                            s.firm_inventory_basis_cents[f] -= taken
                            add_at(firm_consumption_cogs, f, taken)
                        if s.trace_enabled:
                            s.physical_events.append({"kind": "consumer_sale", "firm": f,
                                                      "household": int(h), "units": n,
                                                      "basis_cents": int(taken), "price_cents": value})
                        s.inventory[f] -= n
                        add_at(sold, f, n)
                        add_at(sale_revenues, f, value)
                        want-=n
                        if want:continue
                        bought = True
                        break
                if not bought:
                    if len(eligible_ids) > len(ids) and any(
                        int(s.inventory[f]) > 0 and int(s.prices[f]) <= purchasing_power
                        for f in eligible_ids if f not in ids
                    ):
                        add_at(missed_quote_opportunities, k, 1)
                    classification_budget = purchasing_power if c.discretionary_cash_reserve_cents or portfolio is not None or behaviour is not None else int(s.household_cash[h])
                    if settlement_blocked:
                        portfolio_liquidity_blocked+=1
                        add_at(budget_unmet,k,1)
                        continue
                    if any(int(s.inventory[f])>reserved.get(f,0) and int(s.prices[f]) <= classification_budget for f in ids):
                        raise AssertionError("affordable inventory failed to clear")
                    if any(int(s.prices[f]) <= classification_budget for f in ids):
                        add_at(stock_unmet, k, want)
                        if funded_unmet is not None:
                            f=next(f for f in candidates if int(s.prices[f])<=classification_budget)
                            for _ in range(min(want,classification_budget//int(s.prices[f]))):
                                funded_unmet[f]+=1
                                funded_demand.append(dict(household=int(h),sector=k,firm=f,budget=classification_budget,quote=int(s.prices[f])))
                    else:
                        add_at(budget_unmet, k, 1)
            add_at(s.cumulative_consumption, k, exact_sum(sold[sector_ids]))
        if unfilled_orders is not None:unfilled_orders.extend(macro_closure.household_orders(s,c,funded_demand))
        export_sales=np.zeros(nf,dtype=np.int64)
        export_revenue=np.zeros(nf,dtype=np.int64)
        export_cogs=np.zeros(nf,dtype=np.int64)
        export_row=None
        if foreign.policy(c) is not None:
            export_row=foreign.sell_abroad(s,c,macro_closure.public_reservation(c,s,ns-1,0),export_sales,export_revenue,export_cogs)
            if unfilled_orders is not None:unfilled_orders.extend(foreign.export_orders(s,c,export_row))
        macro_mark("household_consumption")
        public_sales=np.zeros(nf,dtype=np.int64)
        public_revenue=np.zeros(nf,dtype=np.int64)
        public_cogs=np.zeros(nf,dtype=np.int64)
        public_rows=None
        if c.public_budget is not None:
            from civitas.public_budget import procure as public_procure
            public_rows=public_procure(s,c,public_sales,public_revenue,public_cogs)
            if unfilled_orders is not None:unfilled_orders.extend(macro_closure.public_orders(s,c,public_rows))
            macro_mark("government_procurement")
        government_paid,government_cogs=exact_sum(public_revenue),exact_sum(public_cogs)
        # From here on "public" sales mean all sales to buyers other than households and firms.
        if export_row is not None:
            add_nonnegative(public_sales,export_sales);add_nonnegative(public_revenue,export_revenue);add_nonnegative(public_cogs,export_cogs)
        # Investment is physical conversion of already-produced goods into capital.
        # Monetary purchases are firm-to-firm transfers; own-firm conversion
        # requires a goods stock but never fabricates a cash movement.
        capital_added = 0
        capital_purchases = 0
        investment_imputed_value = 0
        investment_plans={} if c.investment_policy is not None else None
        refused=macro_closure.refused_loans(c,cycle_history)
        # Position of the first cash event of the investment phase: interest paid
        # after it cannot inform this period's investment decisions.
        investment_cash_start=len(s.transaction_events)
        if c.credit_enabled:
            from fractions import Fraction
            limit = Fraction(str(c.credit_lender_savings_share))
            lending_caps = np.array(
                [(int(value) * limit.numerator) // limit.denominator
                 for value in s.household_savings], dtype=np.int64)
        else:
            lending_caps = np.zeros(H, dtype=np.int64)
        lending_caps[~active_mask]=0
        if c.capital_enabled and c.capital_investment_budget_share > 0:
            capital_sec = next(i for i, sector in enumerate(c.sectors)
                               if sector.name == c.capital_input_sector)
            suppliers = [f for f in range(capital_sec * nfirm_sector, (capital_sec + 1) * nfirm_sector)
                         if bool(s.firm_active[f])]
            suppliers.sort(key=lambda f: (int(s.prices[f]), f))
            for offset in range(nf):
                f = (s.step + offset) % nf
                if not bool(s.firm_active[f]):
                    continue
                investment_output=int(desired_output[f]) if cycle_rows is None else cycle_rows.get(str(f),{}).get("investment_output",0)
                finance_rate=None
                if macro_closure.get(c,"investment_finance"):
                    finance_rate=c.credit_rate_at(s.step) if market_quotes is None else market_quotes[s.deposit_bridge.credit_bank(f"firm:{s.deposit_bridge.firm_ids[f]}")]["rate_bps"]
                target = macro_closure.capital_target(c,investment_output,finance_rate)
                need = max(0, target - int(s.firm_capital[f]))
                budget = floor_fraction(int(s.firm_cash[f]), c.capital_investment_budget_share)
                if investment_plans is not None:
                    from civitas.investment_policy import need as investment_need,settlement_bound
                    surplus=int(sale_revenues[f])+int(public_revenue[f])+int(procurement.revenues[f])-int(firm_wages[f])-int(procurement.input_cost[f])-int(firm_resource_fees[f])-int(credit_flows.interest_paid_firm[f])
                    realized=int(sold[f])+int(public_sales[f])+int(procurement.sold[f])
                    need=investment_need(c.investment_policy,int(s.firm_capital[f]),target,int(capital_depreciation_losses[f]),int(production[f]),realized,surplus,c,s.step)
                    rate=c.credit_rate_at(s.step) if market_quotes is None else market_quotes[s.deposit_bridge.credit_bank(f"firm:{s.deposit_bridge.firm_ids[f]}")]["rate_bps"]
                    investment_plans[str(f)]=dict(expected_output=investment_output,target=target,opening_after_depreciation=int(s.firm_capital[f]),depreciated=int(capital_depreciation_losses[f]),produced=int(production[f]),sold=realized,operating_surplus=surplus,rate_bps=rate,requested_units=need,acquired_units=0,acquisition_value=0)
                need=macro_closure.funded_need(c,need,refused)
                for supplier in macro_closure.rank_sellers(c,s,suppliers) or suppliers:
                    from civitas.societies import firm_trade
                    if not firm_trade(c,supplier,f,s.step):continue
                    if not need or (budget <= 0 and not c.credit_enabled):
                        break
                    price = int(s.prices[supplier])
                    if c.credit_enabled and supplier != f:
                        # Only originate debt if a stocked, external supplier has
                        # capital goods that baseline available cash cannot buy.
                        headroom = available_credit(s, f, lending_caps,
                                                    c.credit_max_principal_per_firm_cents,bank_config=bank_config)
                        if investment_plans is not None:
                            if rate>c.investment_policy['max_credit_rate_bps']:headroom=0
                            affordable=settlement_bound(s,f,supplier,budget,headroom)
                        else:affordable=budget+headroom
                        desired_units = min(need, int(s.inventory[supplier]),affordable // price)
                        shortfall = macro_closure.loan_amount(c,desired_units*price,max(0, desired_units * price - budget),headroom)
                        if shortfall:
                            rate=c.credit_rate_at(s.step) if market_quotes is None else market_quotes[s.deposit_bridge.credit_bank(f"firm:{s.deposit_bridge.firm_ids[f]}")]["rate_bps"]
                            originate(s, f, shortfall, lending_caps, credit_flows,rate_bps=rate,
                                      term_periods=c.credit_term_periods if c.credit_interest_bps is not None else None,bank_config=bank_config)
                            budget += shortfall
                    funded_budget=settlement_bound(s,f,supplier,budget,0) if investment_plans is not None and supplier!=f else budget
                    units = min(need, int(s.inventory[supplier]), funded_budget // price)
                    if units <= 0:
                        continue
                    value = units * price
                    if supplier != f:
                        s.transfer("firm", f, "firm", supplier, value, "capital_purchase")
                        capital_purchases += value
                        add_at(capital_purchase_spending, f, value)
                        add_at(capital_sale_revenues, supplier, value)
                    # When supplier == f, this is a documented internal inventory
                    # conversion; its valuation is imputed, not a transfer.
                    consumed_basis = acquisition_basis = 0
                    if c.cost_basis_accounting_enabled:
                        consumed_basis = allocated_basis(stock_units=int(s.inventory[supplier]),
                                                        stock_cost_cents=int(s.firm_inventory_basis_cents[supplier]),
                                                        withdrawn_units=int(units))
                        s.firm_inventory_basis_cents[supplier] -= consumed_basis
                        if supplier != f:
                            add_at(firm_capital_goods_cogs, supplier, consumed_basis)
                        acquisition_basis = value if supplier != f else consumed_basis
                        s.firm_capital_basis_cents[f] = checked_add_i64(
                            int(s.firm_capital_basis_cents[f]), int(acquisition_basis))
                    if s.trace_enabled:
                        s.physical_events.append({"kind": "convert_capital", "supplier": int(supplier),
                                                  "buyer": int(f), "units": int(units),
                                                  "basis_cents": int(consumed_basis),
                                                  "capital_cost_cents": int(acquisition_basis),
                                                  "price_cents": int(value)})
                    s.inventory[supplier] -= units
                    add_at(s.firm_capital, f, units)
                    add_at(s.cumulative_capital_goods_converted, capital_sec, units)
                    s.cumulative_capital_added = checked_i64(s.cumulative_capital_added + units, nonnegative=True, label="cumulative_capital_added")
                    capital_added += units
                    investment_imputed_value += value
                    if investment_plans is not None:
                        investment_plans[str(f)]['acquired_units']+=units
                        investment_plans[str(f)]['acquisition_value']+=value
                    need -= units
                    budget -= value

        # Claims fall due once the quarter's trade is done: a ruined company serves its last
        # customers and pays its last wages before it is wound up.
        accident_rows=[]
        if macro_closure.get(c,"accidents"):
            accident_rows,received=macro_closure.settle_accidents(c,s)
            for r in accident_rows:
                opening_distributions[r["firm"]]+=r["paid"];add_at(firm_dividend_payments,r["firm"],r["paid"])
            for h,n in enumerate(received):bank_flows.household_cash_delta[h]+=n
        macro_mark("capital_investment")
        # Capital receipts are revenues for the supplier; purchases are assets
        # for the buyer, NOT current-period operating expenses. Depreciation is
        # valued at the current posted quote; this is an accrual PROFIT PROXY,
        # not a GAAP profit or an inventory cost-of-goods-sold calculation.
        capital_quote = 0
        if c.capital_enabled:
            capital_sec_idx = next(i for i, sec in enumerate(c.sectors)
                                   if sec.name == c.capital_input_sector)
            quotes = s.prices[capital_sec_idx * nfirm_sector:(capital_sec_idx + 1) * nfirm_sector]
            capital_quote = int(quotes.min())
        depreciation_expense_cents = capital_depreciation_losses.astype(object) * capital_quote
        firm_operating_surplus = (sale_revenues.astype(object) + public_revenue + capital_sale_revenues -
                                  firm_wages - firm_resource_fees + procurement.revenues - procurement.purchases)
        firm_profit_proxy = firm_operating_surplus - depreciation_expense_cents
        firm_cost_basis_earnings = (sale_revenues.astype(object) + public_revenue + capital_sale_revenues - public_cogs -
                                    firm_consumption_cogs - firm_capital_goods_cogs -
                                    firm_uncapitalized_labor_cost - firm_book_depreciation_cost + procurement.revenues - procurement.cogs - procurement.losses - np.array(credit_flows.interest_accrued_firm,dtype=object))
        dividends = 0
        from civitas.organizations import enabled as org_enabled,contracts as org_contracts,settle as org_settle
        organization_contracts=org_contracts(s,c) if org_enabled(c) else {}
        organization_distributions=[]
        for f in range(nf):
            profit = int(firm_cost_basis_earnings[f] if c.cost_basis_accounting_enabled
                         else firm_profit_proxy[f])
            contract=organization_contracts.get(s.firm_registry.active_ids[f]) if s.firm_registry is not None else None
            if contract is not None:
                event=org_settle(s,c,f,contract,profit)
                organization_distributions.append(event)
                add_at(firm_dividend_payments,f,event["cents"])
                if event["destination"]=="household":
                    for row in event["payments"]:
                        h,amount=row["id"],row["cents"]
                        add_at(household_income,h,amount);add_at(household_dividends,h,amount);dividends+=amount
                continue
            distributed = min(int(s.firm_cash[f]), floor_fraction(max(0, profit), c.dividend_share))
            # The opt-in liquidator assumes zero recovery for noncash assets.
            # Preserve creditors' full outstanding principal before any owner payout.
            if getattr(c, "firm_lifecycle_enabled", False):
                distributed = creditor_protected_dividend(
                    proposed_cents=int(distributed),
                    cash_cents=int(s.firm_cash[f]),
                    inventory_basis_cents=int(s.firm_inventory_basis_cents[f])+s.input_basis(f),
                    capital_basis_cents=int(s.firm_capital_basis_cents[f]),
                    loan_principal_cents=int(s.firm_loan_liabilities_cents[f])+s.firm_interest(f),
                )
            owners = s.firm_owner_households[f]
            if payout_decisions is not None and s.firm_active[f]:
                args=dict(proposed=int(floor_fraction(max(0, profit), c.dividend_share)),cash=int(s.firm_cash[f]),
                          costs=int(firm_wages[f])+int(procurement.input_cost[f])+int(firm_resource_fees[f]),
                          inventory_basis=int(s.firm_inventory_basis_cents[f])+s.input_basis(f),capital_basis=int(s.firm_capital_basis_cents[f]),
                          principal=int(s.firm_loan_liabilities_cents[f]),interest=int(s.firm_interest(f)))
                distributed,liquidity=macro_closure.payout(c,**args)
                payout_decisions.append(dict(firm=f,**args,paid=distributed,liquidity=liquidity))
            if distributed and len(owners):
                base, remainder = divmod(distributed, len(owners))
                for j, h in enumerate(owners):
                    amount = base + (1 if j < remainder else 0)
                    if amount:
                        s.transfer("firm", f, "household", int(h), amount, "dividend")
                        add_at(household_income, h, amount)
                        add_at(household_dividends, h, amount)
                        add_at(firm_dividend_payments, f, amount)
                        dividends += amount

        if macro_closure.get(c,"disposable_income_budget"):
            s.behaviour_dividend_memory=[int(x) for x in household_dividends]
        # Savings are non-interest-bearing cash, not bank deposits.
        # When enabled, a prior savings balance can fund a documented
        # bilateral capital-goods loan. A household reserves a fraction of its
        # nonnegative disposable income, bounded by its spendable cash above
        # an explicit liquidity floor. Moves are internal balance transfers.
        savings_deposits = 0
        savings_requests={}
        portfolio_savings_offset=len(s.transaction_events) if portfolio is not None else None
        if c.household_savings_rate or portfolio is not None:
            net_income = wages.astype(object) - household_taxes + household_transfers + household_dividends
            for h in active_ids:
                h=int(h)
                amount = min(floor_fraction(max(0, int(net_income[h])), c.household_savings_rate),
                             max(0, int(s.household_cash[h]) - c.household_liquidity_floor_cents))
                if portfolio is not None:
                    amount=contribution(int(s.household_cash[h]),int(s.household_savings[h]),int(net_income[h]),c.household_liquidity_floor_cents,portfolio)
                if amount > 0:
                    if c.deposit_cross_bank_savings:
                        savings_requests[h]=amount
                    else:
                        s.transfer("household", h, "savings", h, amount, "savings_deposit")
                        savings_deposits += amount
        run_demand=0
        if c.deposit_run is not None and s.step==c.deposit_run["step"]:
            for h in active_ids:
                h=int(h)
                if h%c.deposit_bank_count!=c.deposit_run["bank_index"]:continue
                n=max(0,int(s.household_cash[h])-c.household_liquidity_floor_cents)*c.deposit_run["share_bps"]//10000
                run_demand+=n
                if n:savings_requests[h]=max(n,savings_requests.get(h,0))
        if c.deposit_cross_bank_savings:
            savings_deposits=s.deposit_bridge.queue_savings(s,savings_requests,c.household_liquidity_floor_cents)

        deposit_interest=[0]*H
        if portfolio is not None:
            deposit_interest=credit_interest(s,c,opening_ledger)
            for h,n in enumerate(deposit_interest):bank_flows.household_cash_delta[h]+=n
        bank_payout_decisions=None
        if macro_closure.get(c,"bank_payout"):
            bank_dividends,bank_payout_decisions=macro_closure.pay_bank_owners(c,s)
            for h,n in enumerate(bank_dividends):
                bank_flows.household_cash_delta[h]+=n;deposit_interest[h]+=n
                if s.behaviour_dividend_memory is not None:s.behaviour_dividend_memory[h]+=n
        macro_mark("distributions_and_savings")
        if c.firm_lifecycle_enabled:
            close_insolvent(s, credit=credit_flows, flows=lifecycle_flows,
                            cost_basis_enabled=c.cost_basis_accounting_enabled,
                            firms_per_sector=nfirm_sector,priority_rule=c.creditor_priority_rule,
                            credit_term=c.credit_term_periods,scenario=c,accidents=accident_rows)
        equity_events=None;equity_household_delta=[0]*H;equity_firm_delta=[0]*nf
        if c.equity_market_policy is not None:
            from civitas.equity_market import settle as settle_equity
            equity_events,equity_household_delta,equity_firm_delta=settle_equity(s,c)
        if s.deposit_bridge is not None:s.deposit_bridge.provision_period(s,c.loan_loss_provision_bps,c.loan_valuation_marks)
        if c.deposit_funding is not None:
            from civitas.engine_funding import period as funding_period
            funding_period(s.deposit_bridge,s,c.deposit_funding)
        resolution_firm_delta=[0]*nf
        resolution_government_delta=0
        if c.deposit_resolution is not None:
            resolution_firm_delta,resolution_government_delta=s.deposit_bridge.resolve_period(s,c.deposit_resolution,bank_flows,c.contagion_resolution_rounds)
        if bank_config is not None:finish_period(s,bank_config,bank_flows)
        macro_mark("resolution")
        # Verify each household and each firm's period cash-flow identities,
        # not merely the aggregate stock of money.
        end_h_interest,end_f_interest=s.interest_balances()
        for opening,accrued,paid,defaulted,closing in [
            (opening_h_interest,credit_flows.interest_accrued_household,credit_flows.interest_paid_household,credit_flows.interest_defaulted_household,end_h_interest),
            (opening_f_interest,credit_flows.interest_accrued_firm,credit_flows.interest_paid_firm,credit_flows.interest_defaulted_firm,end_f_interest)]:
            if [a+b-d-w for a,b,d,w in zip(opening,accrued,paid,defaulted,strict=True)]!=closing:
                raise AssertionError("interest stock reconciliation violated")
        household_expected = (household_opening_assets + wages - household_taxes +
                              household_transfers + household_dividends - household_purchase_spending -
                              credit_flows.household_principal_advanced +
                              credit_flows.household_principal_repaid + np.array(credit_flows.interest_paid_household,dtype=object) -
                              lifecycle_flows.household_contributions +
                              lifecycle_flows.household_distributions+np.array(bank_flows.household_cash_delta,dtype=object)+np.array(fiscal_flows.cash_delta,dtype=object)+np.array(equity_household_delta,dtype=object))
        household_actual = s.household_cash.astype(object) + s.household_savings
        household_flow_discrepancy = exact_sum(np.abs(household_actual - household_expected))
        if household_flow_discrepancy:
            raise AssertionError("household cash-flow reconciliation violated")
        firm_expected = (firm_opening_cash.astype(object) + sale_revenues + public_revenue + capital_sale_revenues -
                         firm_wages - firm_resource_fees - capital_purchase_spending -
                         firm_dividend_payments + credit_flows.firm_principal_advanced -
                         credit_flows.firm_principal_repaid - np.array(credit_flows.interest_paid_firm,dtype=object) +
                         lifecycle_flows.firm_contributions -
                         lifecycle_flows.firm_distributions + lifecycle_flows.salvage_cash_received -
                         lifecycle_flows.salvage_cash_paid + procurement.revenues - procurement.purchases + np.array(resolution_firm_delta,dtype=object)+np.array(equity_firm_delta,dtype=object))
        firm_flow_discrepancy = exact_sum(np.abs(s.firm_cash - firm_expected))
        if firm_flow_discrepancy:
            raise AssertionError("firm cash-flow reconciliation violated")
        if s.gov_cash != (government_opening_cash + tax_revenue + insurance_revenue - benefit_paid +
                          resource_fees_paid - transfer_spending - (public_payroll["paid"] if public_payroll is not None else 0) - government_paid + fiscal_flows.issued-fiscal_flows.coupon_paid-fiscal_flows.principal_paid-fiscal_flows.transfer_paid +
                          s.journal.get("firm_liquidation_escheat", {}).get("cents", 0)+s.journal.get("firm_public_dividend", {}).get("cents",0)+resolution_government_delta):
            raise AssertionError("government cash-flow reconciliation violated")

        firm_book_equity_discrepancy = None
        if c.cost_basis_accounting_enabled:
            closing = (s.firm_cash.astype(object) + s.firm_inventory_basis_cents.astype(object) +
                       s.firm_capital_basis_cents.astype(object) -
                       s.firm_loan_liabilities_cents.astype(object) +
                       np.array([s.input_basis(f) for f in range(nf)],dtype=object)-np.array(end_f_interest,dtype=object))
            expected = (firm_opening_book_equity + firm_cost_basis_earnings.astype(object) -
                        firm_dividend_payments.astype(object) +
                        credit_flows.firm_principal_defaulted.astype(object) + np.array(credit_flows.interest_defaulted_firm,dtype=object) +
                        lifecycle_flows.firm_contributions.astype(object) -
                        lifecycle_flows.firm_distributions.astype(object) -
                        lifecycle_flows.firm_asset_writeoffs.astype(object) +
                        lifecycle_flows.salvage_cash_received.astype(object) -
                        lifecycle_flows.salvage_basis_sold.astype(object) - lifecycle_flows.input_writeoffs.astype(object) + np.array(resolution_firm_delta,dtype=object)+np.array(equity_firm_delta,dtype=object))
            firm_book_equity_discrepancy = sum(abs(int(a-b)) for a,b in zip(closing,expected))
            if firm_book_equity_discrepancy:
                raise AssertionError("firm book-equity reconciliation violated")
        # Posted-price adjustment: shortage raises prices, excess stock lowers.
        old_prices = s.prices.copy()
        if c.quote_policy is not None:
            from civitas.nominal_economy import quote_rows
            order_unmet=macro_closure.price_pressure(unfilled_orders,funded_demand)
            cost_forecast=max(0,forecast)*c.expectation_policy['cost_expectation_bps']//10000 if c.expectation_policy is not None else 0
            quote_decisions=quote_rows(c,s,old_prices,sold.astype(object)+public_sales+procurement.sold,[order_unmet[f] for f in range(nf)],production,
                                       [int(a)+int(b)+int(d) for a,b,d in zip(firm_wages,firm_resource_fees,procurement.input_cost)],cost_forecast,cycle_rows)
        for f in range(nf):
            if not bool(s.firm_active[f]):
                continue
            sector = c.sectors[f // nfirm_sector]
            prospect = quote_decisions[str(f)]["next"] if quote_decisions is not None else updated_price(
                current=int(s.prices[f]), stock=int(s.inventory[f]),
                units_sold=int(sold[f])+int(public_sales[f])+int(procurement.sold[f]),
                excess_threshold=max(2, math.ceil(expected_demand[f//nfirm_sector] * 0.25 / nfirm_sector)),
                adjustment=c.price_adjustment, floor=c.price_floor_cents,
            )
            if (c.price_update_rule == "affordability_guard" and prospect > int(s.prices[f])
                    and c.price_affordability_floor > 0):
                # Descriptive affordability proxy at the *end* of the period.
                # End-period cash has already paid for observed purchases.
                # No direct transfers or production changes occur here.
                reserve_access = (sector.name == c.savings_essential_sector and
                                  c.savings_emergency_food_enabled and c.household_savings_rate > 0)
                affordable = s.household_cash >= prospect
                if c.discretionary_cash_reserve_cents and sector.name != c.savings_essential_sector:
                    affordable = s.household_cash.astype(object) >= prospect + c.discretionary_cash_reserve_cents
                if reserve_access:
                    # Python-int addition prevents int64 wrap in the guard.
                    affordable = np.logical_or(
                        affordable,
                        (s.household_cash.astype(object) +
                         s.household_savings.astype(object)) >= prospect)
                min_affordable = math.ceil(active_H * c.price_affordability_floor)
                if int(np.count_nonzero(affordable[active_ids])) < min_affordable:
                    prospect = int(s.prices[f])
            s.prices[f] = checked_i64(prospect, nonnegative=True, label="posted price")
        s.last_sales[:] = sold
        add_nonnegative(s.last_sales,procurement.sold)
        add_nonnegative(s.last_sales,public_sales)
        s.last_unmet[:] = stock_unmet
        macro_mark("reprice_and_forecast")
        central_bank_operations=None
        if c.central_bank_enabled:
            from civitas.central_bank_period import execute
            central_bank_operations=execute(s,c)
            macro_mark("central_bank_settlement")
        if policy_decision is not None:
            from civitas.monetary_rule import record
            record(s,c,policy_decision,production,procurement.used)
        s.step = checked_i64(s.step + 1, nonnegative=True, label="step")
        if s.firm_registry is not None:
            s.firm_registry.validate(s,c)
        if nominal_history is None and cycle_history is None and (network is not None or bank_config is not None or fiscal_config is not None):s.validate_dimensions(c)
        if self._audited:s.validate(expected_resources=(s.initial_resource + s.cumulative_resource_regenerated - s.cumulative_resource_extracted))
        expected_stock = (s.cumulative_output.astype(object) - s.cumulative_consumption -
                          s.cumulative_capital_goods_converted -
                          s.cumulative_inventory_liquidated)
        if s.public_assets is not None and c.capital_enabled:
            expected_stock[next(i for i,q in enumerate(c.sectors) if q.name==c.capital_input_sector)]-=s.public_assets['capital_units']
        if network is not None:
            expected_stock-=s.network_inputs_used
        observed_stock = np.array([exact_sum(s.inventory[k * nfirm_sector:(k+1)*nfirm_sector]) for k in range(ns)], dtype=object)
        if s.logistics is not None:
            expected_stock-=np.array(s.logistics.wasted,dtype=object)
            observed_stock+=np.array(s.logistics.totals(),dtype=object)
        if not np.array_equal(expected_stock, observed_stock):
            raise AssertionError("physical product identity violated")

        from civitas.metrics import gini, household_equity_values, signed_wealth_observation
        disposable_income = wages.astype(object) - household_taxes + household_transfers + household_dividends + np.array(deposit_interest,dtype=object)
        if np.any(disposable_income < 0):
            raise AssertionError("negative household disposable income")
        if exact_sum(disposable_income) != (exact_sum(wages) - tax_revenue - insurance_revenue +
                                            transfer_spending + benefit_paid + dividends+fiscal_flows.transfer_paid+sum(deposit_interest)):
            raise AssertionError("household income flow identity violated")
        equity = household_equity_values(s, c)
        modeled_net_worth = (s.household_cash.astype(object) + s.household_savings + equity +
                             s.household_loan_assets_cents+np.array(end_h_interest,dtype=object))
        if s.bank is not None:modeled_net_worth+=np.array(s.bank.deposits,dtype=object)+np.array(s.bank.owner_equity(s),dtype=object)
        if c.central_bank_enabled:
            modeled_net_worth+=np.array(s.deposit_bridge.household_notes(H),dtype=object)
            for bill in s.deposit_bridge.market_book().values():
                if bill["holder"].startswith("h:"):modeled_net_worth[int(bill["holder"].split(":")[1])]+=bill["face"]
        if s.fiscal is not None:modeled_net_worth+=np.array(s.fiscal.claims(H),dtype=object)
        signed_wealth=signed_wealth_observation(modeled_net_worth[active_ids]) if s.deposit_bridge is not None else None
        expected_claims = (household_opening_claims.astype(object) +
                           credit_flows.household_principal_advanced -
                           credit_flows.household_principal_repaid -
                           credit_flows.household_principal_defaulted)
        if not np.array_equal(expected_claims, s.household_loan_assets_cents):
            raise AssertionError("household loan-claim reconciliation violated")
        expected_debts = (firm_opening_debt.astype(object) + credit_flows.firm_principal_advanced -
                          credit_flows.firm_principal_repaid -
                          credit_flows.firm_principal_defaulted)
        if not np.array_equal(expected_debts, s.firm_loan_liabilities_cents):
            raise AssertionError("firm debt reconciliation violated")
        employee_count = int((s.last_employment >= 0).sum())
        workforce_count = exact_sum(s.participation)
        total_sales = exact_sum(sold)
        transaction_price = (float(exact_dot(sold, old_prices)) / total_sales if total_sales else None)
        metrics = {
            "step": s.step, "population": live_n, "households": active_H,
            "labor_force": workforce_count, "labor_participation_rate": (workforce_count / live_n if live_n else None),
            "employed": employee_count, "employment_rate": (employee_count / workforce_count if workforce_count else None),
            "production_units": exact_sum(production), "consumption_units": total_sales,
            "production_by_sector": {q.name: exact_sum(production[i*nfirm_sector:(i+1)*nfirm_sector]) for i,q in enumerate(c.sectors)},
            "consumption_by_sector": {q.name: exact_sum(sold[i*nfirm_sector:(i+1)*nfirm_sector]) for i,q in enumerate(c.sectors)},
            "quoted_price_mean_cents": (float(np.mean(s.prices)) if nf else None),
            "transaction_weighted_price_cents": transaction_price,
            "mean_household_income_cents": (float(household_income[active_ids].mean()) if active_H else None),
            "income_gini": gini(household_income[active_ids]),
            "mean_household_disposable_income_cents": (float(disposable_income[active_ids].mean()) if active_H else None),
            "disposable_income_gini": gini(disposable_income[active_ids]),
            "disposable_income_total_cents": exact_sum(disposable_income),
            "household_gross_wages_cents": exact_sum(wages),
            "household_income_tax_cents": tax_revenue,
            "household_transfer_income_cents": exact_sum(household_transfers),
            "household_dividend_income_cents": exact_sum(household_dividends),
            "mean_household_modeled_net_worth_cents": (float(modeled_net_worth[active_ids].mean()) if active_H else None),
            "modeled_net_worth_gini": signed_wealth["gini"] if signed_wealth is not None else gini(modeled_net_worth[active_ids]),
            "equity_asset_value_cents": exact_sum(equity),
            "mean_household_liquid_wealth_cents": (float(s.household_cash[active_ids].mean()) if active_H else None),
            "liquid_wealth_gini": gini(s.household_cash[active_ids]),
            "household_savings_stock_cents": exact_sum(s.household_savings),
            "household_loan_assets_cents": exact_sum(s.household_loan_assets_cents),
            "firm_loan_liabilities_cents": exact_sum(s.firm_loan_liabilities_cents),
            "loan_origination_cents": exact_sum(credit_flows.firm_principal_advanced),
            "loan_repayment_cents": exact_sum(credit_flows.firm_principal_repaid),
            "loan_defaults_cents": exact_sum(credit_flows.firm_principal_defaulted),
            "loan_discrepancy_cents": (exact_sum(s.household_loan_assets_cents)+(s.bank.principal(s) if s.bank is not None else 0) -
                                       exact_sum(s.firm_loan_liabilities_cents)),
            "household_savings_deposited_cents": savings_deposits,
            "household_savings_withdrawn_cents": s.journal.get("savings_withdrawal", {}).get("cents", 0),
            "household_monetary_assets_cents": exact_sum(s.household_cash.astype(object) + s.household_savings),
            "household_monetary_assets_gini": gini(s.household_cash[active_ids].astype(object) + s.household_savings[active_ids]),
            "household_cashflow_discrepancy_cents": household_flow_discrepancy,
            "firm_cashflow_discrepancy_cents": firm_flow_discrepancy,
            "government_tax_revenue_cents": tax_revenue,
            "government_resource_fee_cents": resource_fees_paid,
            "government_transfer_cents": transfer_spending,
            "government_balance_cents": s.gov_cash,
            "wages_cents": exact_sum(firm_wages), "dividends_cents": dividends,
            "sales_cents": exact_sum(sale_revenues),
            "firm_capital_sales_revenue_cents": exact_sum(capital_sale_revenues),
            "firm_operating_cash_surplus_cents": exact_sum(firm_operating_surplus),
            "firm_capital_depreciation_expense_cents": exact_sum(depreciation_expense_cents),
            "firm_profit_proxy_cents": exact_sum(firm_profit_proxy),
            "firm_cost_basis_accounting_enabled": c.cost_basis_accounting_enabled,
            "firm_inventory_historical_cost_cents": exact_sum(s.firm_inventory_basis_cents),
            "firm_capital_historical_cost_cents": exact_sum(s.firm_capital_basis_cents),
            "firm_resource_input_fees_cents": resource_fees_paid,
            "firm_consumer_cogs_cents": exact_sum(firm_consumption_cogs),
            "firm_capital_goods_cogs_cents": exact_sum(firm_capital_goods_cogs),
            "firm_uncapitalized_labor_cost_cents": exact_sum(firm_uncapitalized_labor_cost),
            "firm_book_depreciation_cents": exact_sum(firm_book_depreciation_cost),
            "firm_cost_basis_earnings_cents": (exact_sum(firm_cost_basis_earnings) if c.cost_basis_accounting_enabled else None),
            "firm_book_equity_discrepancy_cents": firm_book_equity_discrepancy,
            "resource_stock": s.resource, "resource_extracted": used_resource,
            "resource_regenerated": regenerated,
            "automation_adoption": automation,
            "capital_stock_units": exact_sum(s.firm_capital),
            "capital_added_units": capital_added,
            "capital_depreciated_units": capital_depreciated,
            "capital_investment_goods_value_cents": investment_imputed_value,
            "capital_interfirm_purchases_cents": capital_purchases,
            "capital_discrepancy_units": (s.initial_capital_total + s.cumulative_capital_added -
                                          s.cumulative_capital_depreciated -
                                          s.cumulative_capital_liquidated -
                                          exact_sum(s.firm_capital)),
            # Mechanism diagnostics; not a welfare objective or real-world index.
            "quoted_price_spread_mean_cents": float(np.mean([
                int(s.prices[k*nfirm_sector:(k+1)*nfirm_sector].max()) -
                int(s.prices[k*nfirm_sector:(k+1)*nfirm_sector].min())
                for k in range(ns)])),
            "seller_sales_hhi_mean": float(np.mean([
                float(np.sum((sold[k*nfirm_sector:(k+1)*nfirm_sector] /
                              exact_sum(sold[k*nfirm_sector:(k+1)*nfirm_sector])) ** 2))
                if exact_sum(sold[k*nfirm_sector:(k+1)*nfirm_sector]) else None
                for k in range(ns)
                if exact_sum(sold[k*nfirm_sector:(k+1)*nfirm_sector])])) if exact_sum(sold) else None,
            "active_sellers": int(np.count_nonzero(sold)),
            "unmet_stock_demand_units": exact_sum(stock_unmet),
            "unmet_budget_demand_units": exact_sum(budget_unmet),
            "information_missed_purchase_opportunities": exact_sum(missed_quote_opportunities),
            "total_money_cents": s.total_money(),
            "money_discrepancy_cents": s.total_money() + (s.deposit_bridge.treasury_balance() if s.deposit_bridge is not None else 0) - s.initial_total_money - (s.deposit_bridge.issuer_net_issuance() if s.deposit_bridge is not None else 0),
            "resource_discrepancy_units": s.initial_resource + s.cumulative_resource_regenerated - s.cumulative_resource_extracted - s.resource,
            "goods_discrepancy_units": exact_sum(np.abs(expected_stock - observed_stock)),
        }
        if c.discretionary_cash_reserve_cents:
            metrics["discretionary_reserve_blocked_units"] = reserve_blocked
        if c.firm_lifecycle_enabled:
            metrics.update({
                "firm_active_count": int(np.count_nonzero(s.firm_active)),
                "firm_liquidations": lifecycle_flows.liquidations,
                "firm_reentries": lifecycle_flows.entries,
                "firm_reentry_contributions_cents": exact_sum(lifecycle_flows.firm_contributions),
                "firm_liquidation_distributions_cents": exact_sum(lifecycle_flows.household_distributions),
                "firm_liquidation_escheat_cents": s.journal.get("firm_liquidation_escheat", {}).get("cents", 0),
                "firm_liquidation_inventory_units": lifecycle_flows.inventory_scrapped,
                "firm_liquidation_capital_units": lifecycle_flows.capital_scrapped,
                "firm_liquidation_basis_cents": exact_sum(lifecycle_flows.firm_asset_writeoffs)
            })
        if c.firm_reentry_enabled and s.deposit_bridge is not None or lifecycle_flows.settlement_blocked:
            metrics['firm_liquidation_blocked']=lifecycle_flows.settlement_blocked
            metrics['bankruptcy_job_losses']=sum(int((s.last_employment==e['firm']).sum()) for e in s.lifecycle_events if e['kind']=='firm_liquidation')
        if c.firm_entry_mode=="incorporation_v1":
            metrics["firm_incorporations"]=lifecycle_flows.incorporations
        if c.firm_salvage_enabled:
            metrics.update({
                "firm_salvage_inventory_units":lifecycle_flows.salvage_inventory_units,
                "firm_salvage_capital_units":lifecycle_flows.salvage_capital_units,
                "firm_salvage_inventory_sales_cents":lifecycle_flows.salvage_inventory_cents,
                "firm_salvage_capital_sales_cents":lifecycle_flows.salvage_capital_cents,
                "firm_salvage_basis_sold_cents":exact_sum(lifecycle_flows.salvage_basis_sold),
                "firm_salvage_realized_gain_cents":exact_sum(lifecycle_flows.salvage_cash_received)-exact_sum(lifecycle_flows.salvage_basis_sold),
            })
        if c.creditor_priority_rule == "seniority_pro_rata_v1":
            if credit_flows.maturity_default_cents!=credit_flows.maturity_liquidity_gap_cents:
                raise AssertionError("matured principal loss differs from liquidity gap")
            if credit_flows.maturity_default_cents+credit_flows.liquidation_default_cents!=exact_sum(credit_flows.firm_principal_defaulted):
                raise AssertionError("default causes do not sum to principal writeoffs")
            metrics.update({
                "matured_principal_due_cents":credit_flows.maturity_due_cents,
                "maturity_liquidity_gap_cents":credit_flows.maturity_liquidity_gap_cents,
                "contractual_maturity_default_cents":credit_flows.maturity_default_cents,
                "liquidation_default_cents":credit_flows.liquidation_default_cents,
                "book_insolvency_closures":lifecycle_flows.book_insolvencies,
                "exhaustion_only_closures":lifecycle_flows.exhausted_closures,
                **({"illiquidity_closures":lifecycle_flows.illiquid_closures} if macro_closure.get(c,"arrears_limit_quarters") else {}),
            })
        if s.next_loan_id is not None:
            from civitas.interest import delinquent_principal
            metrics.update({"interest_accrued_cents":sum(credit_flows.interest_accrued_firm),
                "interest_paid_cents":sum(credit_flows.interest_paid_firm),
                "interest_defaulted_cents":sum(credit_flows.interest_defaulted_firm),
                "household_interest_assets_cents":sum(end_h_interest),
                "firm_interest_liabilities_cents":sum(end_f_interest),
                "interest_discrepancy_cents":sum(end_h_interest)+(s.bank.interest(s) if s.bank is not None else 0)-sum(end_f_interest),
                "interest_remainder_discarded_10000th_cents":credit_flows.discarded_interest_remainder,
                "delinquent_principal_cents":delinquent_principal(s,s.step-1),
                "matured_total_due_cents":credit_flows.maturity_total_due_cents,
                "maturity_total_liquidity_gap_cents":credit_flows.maturity_total_gap_cents,
                "base_money_cents":s.total_money(),"broad_money_cents":s.total_money()-s.gov_cash-(s.bank.reserves-sum(s.bank.deposits) if s.bank is not None else 0)})
        if c.refinancing_orders is not None:
            metrics["refinancing_decisions"]=credit_flows.refinancing_decisions
        if credit_flows.maturity_settlement_blocked_cents or c.firm_reentry_enabled and s.deposit_bridge is not None:
            metrics.update(maturity_settlement_blocked_cents=credit_flows.maturity_settlement_blocked_cents,
                           maturity_arrears_cents=credit_flows.maturity_arrears_cents)
        if macro_closure.houses(c):
            homes=[f for f in range(nf) if c.sectors[f//nfirm_sector].name==c.capital_input_sector]
            metrics.update(housing_purchases_cents=exact_sum(sale_revenues[homes]),
                           housing_reference_cents=exact_sum(sold[homes])*c.sectors[homes[0]//nfirm_sector].price_cents)
        if macro_closure.get(c,"debt_rule"):metrics["fiscal_debt_correction_cents"]=debt_cut
        if export_row is not None:metrics.update(foreign.measurements(c,s.step-1,export_row,imports_paid))
        if public_rows is not None:
            from civitas.public_budget import measurements
            metrics.update(measurements(c,s,public_rows,public_payroll,employee_count,workforce_count,government_cogs))
            metrics.update(fiscal_income_tax_assessed_cents=tax_assessed,fiscal_income_tax_uncollected_cents=tax_assessed-tax_revenue,
                           ordinary_transfer_appropriation_cents=ordinary_transfer_budget,ordinary_transfer_unpaid_cents=ordinary_transfer_budget-transfer_spending)
        if tax_rows is not None:
            metrics.update(fiscal_social_contributions_cents=insurance_revenue,fiscal_unemployment_benefits_cents=benefit_paid,
                           fiscal_tax_decisions=tax_rows,fiscal_benefit_decisions=benefit_rows,
                           fiscal_social_contributions_uncollected_cents=sum(r['contribution_due']-r['contribution_paid'] for r in tax_rows),
                           fiscal_unemployment_benefits_unpaid_cents=sum(r['due']-r['paid'] for r in benefit_rows))
        if fiscal_config is not None:
            metrics.update(fiscal_metrics(s,fiscal_flows,fiscal_config))
            metrics.update({'base_money_cents':s.total_money(),'broad_money_cents':s.total_money()-s.gov_cash-(s.bank.reserves-sum(s.bank.deposits) if s.bank is not None else 0)})
        if bank_config is not None:
            metrics.update(bank_metrics(s,bank_flows,bank_config))
            metrics.update({"bank_loan_origination_cents":exact_sum(credit_flows.firm_principal_advanced),
                            "bank_loan_repayment_cents":exact_sum(credit_flows.firm_principal_repaid),
                            "bank_interest_paid_cents":sum(credit_flows.interest_paid_firm)})
        if equity_events is not None:
            from civitas.equity_market import observations as equity_observations
            metrics.update(equity_market_events=equity_events,equity_market=equity_observations(s,c),equity_primary_subscription_cents=s.journal.get("equity_primary_subscription",{}).get("cents",0),equity_secondary_trade_cents=s.journal.get("equity_secondary_trade",{}).get("cents",0))
        if investment_plans is not None:metrics["investment_plans"]=investment_plans
        if macro_closure.get(c,"loan_refusal_bps") is not None:metrics["loan_refusal_bps"]=refused
        if bank_payout_decisions is not None:metrics.update(bank_payout_decisions=bank_payout_decisions,bank_owner_dividends_cents=sum(r['paid'] for r in bank_payout_decisions))
        losses=sum(r["paid"] for r in accident_rows)
        if sum(opening_distributions)-losses:metrics['firm_opening_distribution_cents']=sum(opening_distributions)-losses
        if macro_closure.get(c,"accidents"):metrics.update(accident_claims=accident_rows,uninsured_loss_cents=losses)
        if behaviour is not None:
            metrics.update(household_consumption_budget_cents=exact_sum(behaviour_budget),
                           household_budget_from_income_cents=exact_sum(behaviour_from_income),
                           household_budget_from_wealth_cents=exact_sum(behaviour_from_wealth),
                           household_budget_unspent_cents=exact_sum(behaviour_remaining))
        if portfolio is not None or portfolio_liquidity_blocked:
            metrics["settlement_blocked_consumer_purchases"]=portfolio_liquidity_blocked
        if portfolio is not None:
            metrics["portfolio_savings_offset"]=portfolio_savings_offset
            for k in ("demand","savings"):
                metrics[f"bank_{k}_interest_cents"]=s.journal.get(f"bank_{k}_interest",{}).get("cents",0)
        if nominal_history is not None:
            if quote_decisions is not None:metrics['firm_quote_decisions']=quote_decisions;metrics['funded_unmet_quotes']=funded_demand
            if wage_offers is not None:
                hires=[int((s.last_employment==f).sum()) for f in range(nf)]
                vacancies=[max(0,n-h) for n,h in zip(funded_slots,hires,strict=True)]
                metrics['wage_market']=dict(offers=wage_offers,funded_slots=funded_slots,hires=hires,vacancies=vacancies)
            if c.expectation_policy is not None:metrics['nominal_expectations']=dict(forecast_bps=forecast,information_step=s.step-2 if s.step>1 else None,substitutions=substitutions)
        if policy_decision is not None:
            metrics["monetary_policy_decision"]=policy_decision
        if market_quotes is not None:
            metrics["market_lending_quotes"]=market_quotes
        if central_bank_operations is not None:
            metrics["central_bank_operations"]=central_bank_operations
            if c.open_market_policy is not None:
                if c.fiscal_monetary_regime is not None or any(r['kind'] in ('omo_auction','omo_restructure','omo_bank_trade') for r in c.open_market_policy['requests']):
                    from civitas.sovereign_bonds import observations as sovereign_observations
                    metrics['sovereign_market']=sovereign_observations(c.open_market_policy,s.step-1,central_bank_operations,s.deposit_bridge.market_book())
                from civitas.household_bills import KINDS as hh_bill_kinds,observations as bill_observations
                if any(r['kind'] in hh_bill_kinds for r in c.open_market_policy['requests']):
                    metrics['household_bill_market']=bill_observations(s.deposit_bridge,len(s.household_cash),s.step-1)
            if c.central_bank_facility is not None:
                metrics["central_bank_facility_loss_cents"]=sum(r.get("issuer_loss",0) for r in central_bank_operations)+sum(sum(r.get("issuer_debt",{}).values()) for r in s.bank_events if r["kind"]=="bank_resolution")
                metrics["central_bank_facility_outstanding_cents"]=s.deposit_bridge.facility_debt()
        if s.deposit_bridge is not None:
            if signed_wealth["negative_count"]:
                metrics["modeled_net_worth_gini_undefined_reason"]=signed_wealth["undefined_reason"]
                metrics["negative_modeled_net_worth_households"]=signed_wealth["negative_count"]
                metrics["negative_modeled_net_worth_total_cents"]=signed_wealth["negative_total_cents"]
            metrics["base_money_cents"]=s.deposit_bridge.money()["base_minor"]
            metrics["broad_money_cents"]=s.deposit_bridge.money()["broad_minor"]
            metrics["bank_insolvent"]=int(s.bank.equity(s)<0)
            metrics["bank_loan_loss_allowance_cents"]=sum(s.deposit_bridge.allowances().values())
            if c.deposit_funding is not None:
                from civitas.engine_funding import observations as funding_observations
                metrics.update(funding_observations(s.deposit_bridge,s.step-1,s.bank_events))
            if c.deposit_resolution is not None:
                metrics["bank_resolutions_count"]=sum(e["kind"]=="bank_resolution" for e in s.bank_events)
                metrics["bank_protection_paid_cents"]=sum(e["paid"] for e in s.bank_events if e["kind"]=="funded_deposit_protection")
                metrics["bank_protected_loss_cents"]=sum(sum(e["protected"].values()) for e in s.bank_events if e["kind"]=="bank_resolution")
            if c.contagion_resolution_rounds is not None or c.loan_valuation_marks is not None:
                from civitas.financial_network import observations as financial_observations
                metrics["financial_network"]=financial_observations(s.deposit_bridge,c,s.step-1,s.bank_events)
            if c.deposit_prudential is not None:
                metrics["bank_prudential_books"]=s.deposit_bridge.risk_observations(s,s.step-1)
            if s.deposit_bridge.network is not None:
                metrics["commercial_bank_books"]=s.deposit_bridge.bank_books()
                metrics["bank_insolvent_count"]=sum(r["equity"]<0 for r in metrics["commercial_bank_books"].values())
                if c.deposit_cross_bank_savings:
                    pending=s.deposit_bridge.pending_orders()
                    metrics["bank_pending_payment_count"]=len(pending)
                    metrics["bank_pending_payment_cents"]=sum(o["amount"] for o in pending)
                    metrics["bank_queued_payment_submissions"]=sum(e["kind"]=="payment_submitted" for e in s.bank_events)
                    metrics["bank_queued_payment_settlements"]=sum(e["kind"]=="payment_attempt" and e["status"]=="settled" for e in s.bank_events)
                    if c.deposit_run is not None:
                        policy=c.deposit_run
                        def cohort(o):
                            return o["submitted_step"]==policy["step"] and int(o["source"].split(":")[1])%c.deposit_bank_count==policy["bank_index"]
                        metrics["bank_run_demand_cents"]=run_demand
                        metrics["bank_run_cohort_submitted_cents"]=sum(e["order"]["amount"] for e in s.bank_events
                            if e["kind"]=="payment_submitted" and cohort(e["order"]))
                        metrics["bank_run_cohort_settled_cents"]=sum(s.deposit_bridge.network.order(e["id"]).amount for e in s.bank_events
                            if e["kind"]=="payment_attempt" and e["status"]=="settled"
                            and cohort(asdict(s.deposit_bridge.network.order(e["id"]))))
                        metrics["bank_run_cohort_pending_cents"]=sum(o["amount"] for o in pending if cohort(o))
        if org_enabled(c):
            forms=[organization_contracts.get(i,{"form":"investor"})["form"] for i in s.firm_registry.active_ids if i is not None]
            metrics.update(organization_investor_firms=forms.count("investor"),organization_cooperative_firms=forms.count("cooperative"),organization_public_firms=forms.count("public"),organization_worker_surplus_cents=sum(x["cents"] for x in organization_distributions if x["form"]=="cooperative"),firm_public_dividends_cents=sum(x["cents"] for x in organization_distributions if x["form"]=="public"),organization_votes=sum(x["votes"] for x in organization_distributions))
            from civitas.balance_sheet import capture_book_snapshot
            metrics.update({k:v for k,v in capture_book_snapshot(s,c).totals().items() if k in {"government_public_enterprise_equity_cents","government_book_net_worth_including_public_equity_cents"}})
        if s.firm_registry is not None:
            metrics['legal_firms_created_total'] = len(s.firm_registry.records)
            metrics['legal_firms_closed_total'] = sum(r.closed_step is not None for r in s.firm_registry.records)
        if deployment_enabled(c):
            paid=np.zeros(H,dtype=object)
            for row in (s.technology.research or {}).values():
                if row["at_step"]==s.step-1:
                    for p in row["payments"]:paid[p["household"]]+=p["cents"]
            for row in s.technology.adoption.values():
                if row["at_step"]==s.step-1:
                    for p in row["payments"]:paid[p["household"]]+=p["cents"]
            all_income=disposable_income+paid
            all_employed=employee_count+len(research_workers|learning_workers)
            metrics.update(technology_deployed_firms=sum(t is not None for t in tech_profiles),technology_deployed_output_units=sum(int(production[f]) for f,t in enumerate(tech_profiles) if t is not None),technology_total_employed=all_employed,technology_total_employment_rate=all_employed/workforce_count if workforce_count else None,technology_total_labor_income_cents=exact_sum(wages)+sum(paid),technology_disposable_income_total_cents=exact_sum(all_income),technology_disposable_income_gini=gini(all_income[active_ids]))
        if network is not None:
            metrics.update({"intermediate_purchases_cents":exact_sum(procurement.purchases),
                "intermediate_seller_cogs_cents":exact_sum(procurement.cogs),
                "intermediate_inputs_used":{cid:int(procurement.used[k]) for k,cid in enumerate(network.catalog.sector_outputs)}})
        if s.environment is not None:
            current=s.environment.to_dict()
            metrics["environment_stocks"]=current["stocks"]
            for field in ("extracted","regenerated","emitted","sunk"):
                metrics["environment_"+field]={cid:value-opening_environment[field][cid] for cid,value in current[field].items()}
            metrics["environment_discrepancies"]=s.environment.discrepancies(network.environment)
        if s.logistics is not None:
            metrics.update({'input_owned_basis_cents':sum(s.input_basis(f) for f in range(nf)),
                'input_spoilage_basis_cents':exact_sum(procurement.losses),
                'input_liquidation_basis_cents':exact_sum(lifecycle_flows.input_writeoffs),
                'pending_shipments':len(s.logistics.shipments),
                'input_waste_cumulative':dict(zip(network.catalog.sector_outputs,s.logistics.wasted,strict=True))})
        if catalog is not None:
            metrics["commodity_opening_balances"]=opening_commodities["totals"]
            metrics["commodity_closing_balances"]=catalog.snapshot(s,c.firms_per_sector)["totals"]
            net={q.id:0 for q in catalog.commodities}
            for k,cid in enumerate(catalog.sector_outputs):
                a=k*nfirm_sector;b=a+nfirm_sector
                net[cid]=exact_sum(production[a:b])-exact_sum(sold[a:b])-exact_sum(public_sales[a:b])-int(procurement.used[k])-(
                    int(s.cumulative_inventory_liquidated[k])-int(opening_scrap[k]))-(
                    int(s.cumulative_capital_goods_converted[k])-int(opening_conversion[k]))
                if s.logistics is not None:net[cid]-=s.logistics.wasted[k]-opening_input_waste[k]
            net[catalog.resource]=regenerated-used_resource
            net[catalog.capital]=capital_added-capital_depreciated-lifecycle_flows.capital_scrapped+sum(r["delivered"] for r in public_rows or [] if r["purpose"]=="investment")
            if s.environment is not None:
                for cid in s.environment.stocks:
                    net[cid]=(metrics["environment_regenerated"].get(cid,0)-metrics["environment_extracted"].get(cid,0)+
                              metrics["environment_emitted"].get(cid,0)-metrics["environment_sunk"].get(cid,0))
            metrics["commodity_discrepancies"]={cid:metrics["commodity_opening_balances"][cid]+net[cid]-
                metrics["commodity_closing_balances"][cid] for cid in net}
            if any(metrics["commodity_discrepancies"].values()):raise AssertionError("typed commodity stock mismatch")
            metrics["commodity_units"]={q.id:q.unit for q in catalog.commodities}
        if s.social is not None:metrics.update(social_referrals_available=len(peer_offers),social_peer_quotes=len(peer_events))
        period = Period(metrics, {key: dict(value) for key, value in s.journal.items()},
                        list(s.transaction_events), list(s.noncash_events), list(s.physical_events),
                        financial_transactions=list(s.financial_events),bank_transactions=list(s.bank_events),fiscal_transactions=list(s.fiscal_events),
                        lifecycle_transactions=list(s.lifecycle_events),
                        firm_identity_transactions=list(s.firm_identity_events),
                        firm_period_ids=([s.firm_registry.id_at_period(f,s.step) for f in range(nf)] if s.firm_registry is not None else None),governance_transactions=organization_distributions,social_transactions=peer_events)
        if monetary_start is not None:
            period.monetary_transactions=s.deposit_bridge.event_slice(monetary_start) if self._audited else []
        if c.crisis_protocol is not None:
            from civitas.crisis_protocol import observations as crisis_observations,audit as audit_crisis
            period.metrics["crisis_protocol"]=crisis_observations(c,s.step-1,period)
            audit_crisis(c,s.step-1,period)
        if s.trace_enabled and self._audited:
            from civitas.ledger_audit import audit_period
            audit_period(opening_ledger, s, period)
            if monetary_start is not None:
                from civitas.deposit_audit import audit_monetary_period
                audit_monetary_period(opening_ledger,opening_book,s,period,monetary_start)
                if portfolio is not None:
                    from civitas.portfolio import audit_interest,audit_access
                    audit_interest(opening_ledger,period,portfolio)
                    audit_access(opening_ledger,period,c,opening_redemption)
            from civitas.physical_audit import audit_physical_period
            audit_physical_period(opening_physical, s, period, c)
            if investment_plans is not None:
                from civitas.investment_policy import audit as audit_investment
                audit_investment(period,c,opening_physical,opening_book,cash_cut=investment_cash_start)
            from civitas.balance_sheet import audit_book_period
            period.book_balance_report = audit_book_period(opening_book, s, period, c)
            from civitas.firm_lifecycle_audit import audit_firm_lifecycle
            audit_firm_lifecycle(opening_active, s, period)
            if opening_registry is not None:
                from civitas.firm_identity_audit import audit_firm_identity
                audit_firm_identity(opening_registry,s,period,scenario=c,opening_cash=opening_ledger.household)
                if equity_events is not None:
                    from civitas.equity_market import audit as audit_equity
                    audit_equity(opening_registry,s,period,c)
            if c.creditor_priority_rule == 'seniority_pro_rata_v1':
                from civitas.firm_claims_audit import audit_claims_period
                audit_claims_period(opening_book,opening_contracts,s,period,c)
        if macro is not None:
            period.metrics["macro_chronology"] = macro.finish()
            from civitas.macro_observation import observe_macro
            period.metrics.update(observe_macro(c, period, old_prices))
            if public_rows is not None:
                from civitas.public_budget import audit as audit_public_budget,cash_statement
                if self._audited:audit_public_budget(c,period,opening_ledger,s)
                period.metrics["public_cash_statement"]=cash_statement(period)
                if c.fiscal_monetary_regime is not None:
                    from civitas.fiscal_monetary import observations as fiscal_monetary_observations
                    period.metrics["fiscal_monetary_regime"]=fiscal_monetary_observations(c,period)
                if tax_rows is not None and self._audited:
                    from civitas.tax_policy import audit as audit_tax
                    audit_tax(c,period,s)
            if policy_decision is not None and self._audited:
                from civitas.monetary_rule import audit_decision
                if (audit_decision(c,opening_book.step,opening_book.policy_history)!=policy_decision
                        or s.deposit_bridge.policy_history[-1]["output"]!=period.metrics["macro_reference_net_output_cents"]):
                    raise AssertionError("monetary rule decision or observation differs")
        if unfilled_orders is not None:period.metrics['unfilled_orders']=deepcopy(unfilled_orders)
        if payout_decisions is not None:period.metrics['payout_decisions']=payout_decisions
        if cycle_rows is not None:
            from civitas.business_cycle import observations,audit_period as audit_cycle
            observations(period,cycle_rows,funded_demand,s)
            period.metrics['business_cycle_plans']=deepcopy(cycle_rows)
            period.metrics['business_cycle_funded_unmet']=deepcopy(funded_demand)
            if self._audited:
                audit_cycle(c,s,period,opening_physical,cycle_history,cycle_rows,funded_demand)
                macro_closure.audit(c,s,period,closure_opening_cash,cycle_rows,closure_opening_banks)
                if macro_closure.get(c,"accidents"):macro_closure.audit_accidents(c,s,period,period.firm_period_ids,closure_opening_cash)
                foreign.audit(c,s,period,foreign_opening_cash)
            cycle_history.append(deepcopy(cycle_rows))
        if nominal_history is not None:
            from civitas.nominal_economy import indices,audit_period as audit_nominal
            observed_indices=indices(c,period,old_prices,nominal_history)
            if observed_indices is not None:
                period.metrics['price_indices']=observed_indices
                from civitas.nominal_index_audit import real_contracts
                period.metrics['real_debt_observation']=real_contracts(c,period,nominal_history)
            if self._audited:audit_nominal(c,s,period,old_prices,nominal_history)
            nominal_history.append(deepcopy(dict(step=s.step-1,wages=wage_offers,vacancies=vacancies if wage_offers is not None else None,
                hires=hires if wage_offers is not None else None,workforce=workforce_count,employed=employee_count,**({'public_employed':len(public_payroll['workers'])} if macro_closure.get(c,"wage_slack") else {}),forecast=forecast,
                indices=observed_indices,closing_prices=[int(x) for x in s.prices])))
        if self._audited and (nominal_history is not None or cycle_history is not None):s.validate_dimensions(c,history=self.history_audit_every==1)
        return period

    def verify_history(self) -> None:
        """Full validation, including the replay of the journal from genesis."""
        self.state.validate_dimensions(self.scenario)
        self.state.validate()

    def run(self, steps: int | None = None) -> list[Period]:
        count = self.scenario.steps if steps is None else steps
        if type(count) is not int or count < 0:
            raise ValueError("steps must be nonnegative integer")
        return [self.step() for _ in range(count)]
