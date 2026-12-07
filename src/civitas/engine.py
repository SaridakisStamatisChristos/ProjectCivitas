"""Discrete-time sequential economy; explicit order and conserved transactions.

Order each period: regenerate -> automation -> hire/pay wages -> produce ->
collect wage tax -> redistribute -> consume -> pay dividends -> reprice -> audit.
Markets are posted-price, budget constrained, with finite stock and rationing.
No issuance, mortality or reproduction. v0.2 adds optional physical capital, savings and bilateral credit.
"""
from __future__ import annotations
from dataclasses import dataclass, field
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
from civitas.dividend_policy import (creditor_protected_dividend, treasury_dividend,
    payroll_credit_enabled, debt_protected_treasury_dividend, capital_treasury_dividend)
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


class Simulation:
    def __init__(self, scenario: Scenario, *, state: State | None = None,
                 rng_state: dict | None = None):
        scenario.validate()
        self.scenario = scenario
        self.rng = np.random.default_rng(scenario.seed)
        self.state = state if state is not None else self._initialize()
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
        for _ in range(nf):
            k = min(h, max(1, round(h * c.ownership_fraction))) if h else 0
            owners.append(np.sort(owner_rng.choice(h, k, replace=False)).astype(np.int64))
        hh = np.full(h, c.initial_household_cash_cents, dtype=np.int64)
        ff = np.full(nf, c.initial_firm_cash_cents, dtype=np.int64)
        initial_capital_basis = 0
        if c.capital_enabled and c.cost_basis_accounting_enabled:
            initial_quote = next(sec.price_cents for sec in c.sectors if sec.name == c.capital_input_sector)
            initial_capital_basis = c.initial_capital_units_per_firm * initial_quote
        state = State(
            step=0,
            household_of_agent=np.arange(n, dtype=np.int64) // c.household_size,
            participation=self.rng.random(n) < c.labor_participation,
            skills=self.rng.uniform(0.75, 1.25, size=(n, ns)).astype(np.float64),
            household_cash=hh, household_savings=np.zeros(h, dtype=np.int64), firm_cash=ff, gov_cash=0,
            firm_capital=np.full(nf, c.initial_capital_units_per_firm if c.capital_enabled else 0, dtype=np.int64),
            initial_capital_total=nf * (c.initial_capital_units_per_firm if c.capital_enabled else 0),
            inventory=np.zeros(nf, dtype=np.int64),
            firm_inventory_basis_cents=np.zeros(nf, dtype=np.int64),
            firm_capital_basis_cents=np.full(nf, initial_capital_basis, dtype=np.int64),
            household_loan_assets_cents=np.zeros(h, dtype=np.int64),
            firm_loan_liabilities_cents=np.zeros(nf, dtype=np.int64), loans=[],
            prices=np.array([sector.price_cents for sector in c.sectors for _ in range(c.firms_per_sector)], dtype=np.int64),
            resource=c.initial_resource,
            initial_total_money=exact_sum(hh) + exact_sum(ff),
            initial_resource=c.initial_resource,
            firm_owner_households=tuple(owners),
            last_sales=np.zeros(nf, dtype=np.int64),
            last_unmet=np.zeros(ns, dtype=np.int64),
            last_employment=np.full(n, -1, dtype=np.int32),
            cumulative_output=np.zeros(ns, dtype=np.int64),
            cumulative_consumption=np.zeros(ns, dtype=np.int64),
            cumulative_capital_goods_converted=np.zeros(ns, dtype=np.int64),
        )
        from civitas.budget_demand import incremental_enabled
        if incremental_enabled(c):
            state.prior_dividends_cents = np.zeros(h, dtype=np.int64)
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
        state = self.state
        state.validate_dimensions(self.scenario)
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
        expected_demand=[active_H*q.demand_probability if needs is None else float(needs[k].sum()) for k,q in enumerate(c.sectors)]
        from civitas.production_network import ProductionNetwork, Procurement, procure
        network=ProductionNetwork.from_scenario(c) if c.production_network is not None else None
        procurement=Procurement.empty(nf,ns)
        network_forecast=network.forecasts(c,active_H,s) if network else None
        s.journal = {}
        s.transaction_events = []
        s.noncash_events = []
        s.physical_events = []
        s.lifecycle_events = []
        s.firm_identity_events = []
        s.financial_events = []
        s.bank_events = []
        s.fiscal_events = []
        wages = np.zeros(H, dtype=np.int64)
        household_income = np.zeros(H, dtype=np.int64)
        household_taxes = np.zeros(H, dtype=np.int64)
        household_transfers = np.zeros(H, dtype=np.int64)
        household_dividends = np.zeros(H, dtype=np.int64)
        household_purchase_spending = np.zeros(H, dtype=np.int64)
        household_opening_assets = s.household_cash.astype(object) + s.household_savings
        reserve_policy = c.reserve_savings
        reserve_opening_cash = s.household_cash.copy() if reserve_policy is not None else None
        reserve_withdrawals = np.zeros(H, dtype=np.int64) if reserve_policy is not None else None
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
        if c.cost_basis_accounting_enabled:
            firm_opening_book_equity = (s.firm_cash.astype(object) +
                                        s.firm_inventory_basis_cents.astype(object) +
                                        s.firm_capital_basis_cents.astype(object) -
                                        s.firm_loan_liabilities_cents.astype(object) +
                                        np.array([s.input_basis(f) for f in range(nf)],dtype=object)-np.array(opening_f_interest,dtype=object))
        credit_flows = CreditFlows.empty(s)
        lifecycle_flows = LifecycleFlows.empty(s)
        if fiscal_config is not None:fiscal_start(s,fiscal_config,fiscal_flows)
        if c.firm_lifecycle_enabled and c.firm_reentry_enabled:
            reenter(s, contribution_cents=c.firm_reentry_contribution_cents,
                    flows=lifecycle_flows,scenario=c)
        if bank_config is not None:start_period(s,bank_config,bank_flows)
        if c.credit_enabled:
            service_loans(s, repayment_fraction=c.credit_repayment_fraction,
                          term=c.credit_term_periods,
                          reserve_cents=c.credit_firm_cash_reserve_cents,
                          flows=credit_flows,priority_rule=c.creditor_priority_rule)
        if bank_config is not None:resolve(s,bank_flows,'service')
        if network is not None and network.logistics is not None:
            from civitas.logistics import begin_period
            begin_period(s,network.logistics,procurement)
        if network is not None and network.environment is not None:
            from civitas.environment import begin_environment
            opening_environment=s.environment.to_dict()
            begin_environment(s,network.environment)
        firm_consumption_cogs = np.zeros(nf, dtype=np.int64)
        firm_capital_goods_cogs = np.zeros(nf, dtype=np.int64)
        firm_uncapitalized_labor_cost = np.zeros(nf, dtype=np.int64)
        firm_book_depreciation_cost = np.zeros(nf, dtype=np.int64)
        capital_sale_revenues = np.zeros(nf, dtype=np.int64)
        # Forecast-only quantities; never add to household sales or cash revenue.
        feedback = c.capital_demand_feedback == "fulfilled_v1"
        capital_external_units = np.zeros(nf, dtype=np.int64) if feedback else None
        capital_internal_units = np.zeros(nf, dtype=np.int64) if feedback else None
        capital_purchase_spending = np.zeros(nf, dtype=np.int64)
        firm_dividend_payments = np.zeros(nf, dtype=np.int64)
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

        payroll_credit = payroll_credit_enabled(c)
        if payroll_credit:
            # One conserved lending budget per household for the entire period,
            # after servicing existing contracts. No capital purchase path here.
            from fractions import Fraction
            share = Fraction(str(c.credit_lender_savings_share))
            payroll_caps = np.array([int(v)*share.numerator//share.denominator
                                     for v in s.household_savings],dtype=np.int64)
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
        if deployment_enabled(c) and network is not None:network_forecast=network.forecasts(c,active_H,s)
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
            desired_output[f] = need
            if c.capital_enabled:
                cap=max(0,int(s.firm_capital[f])-research_capital.get(f,0))
                if tech is not None and cap<tech["capital_min_units"]:continue
                need = min(need, cap * c.capital_output_per_unit)
            if not need:
                continue
            expected_units_per_worker = labor_multiplier(c,f,tech,automation)
            payroll_cash = int(s.firm_cash[f])
            if payroll_credit and sector.wage_cents:
                payroll_cash += available_credit(s, f, payroll_caps,
                                                  c.credit_max_principal_per_firm_cents)
            worker_count = min(exact_sum(candidate),
                               math.ceil(need / expected_units_per_worker),
                               payroll_cash // sector.wage_cents if sector.wage_cents else exact_sum(candidate))
            if worker_count <= 0:
                continue
            available = np.flatnonzero(candidate)
            if c.restrict_labor_hiring:
                available = available[self.agent_regions[available] == self.firm_regions[f]]
            if tech is not None:available=available[s.skills[available,sec]*10000>=tech["skill_floor_bps"]]
            ranked = available[np.argsort(-s.skills[available, sec], kind="stable")]
            selected = ranked[:worker_count]
            if payroll_credit:
                # Fund only actual selected workers, never speculative cash
                # balances or dividends. All borrowed cents fund this payroll.
                shortfall = max(0,len(selected)*sector.wage_cents-int(s.firm_cash[f]))
                if shortfall:
                    originate(s, f, shortfall, payroll_caps, credit_flows)
            candidate[selected] = False
            s.last_employment[selected] = f
            if sector.wage_cents:
                indices, counts = np.unique(s.household_of_agent[selected], return_counts=True)
                for hh, count in zip(indices, counts):
                    amount = int(count) * sector.wage_cents
                    s.transfer("firm", f, "household", int(hh), amount, "wages")
                    add_at(wages, hh, amount)
                    add_at(household_income, hh, amount)
                    add_at(firm_wages, f, amount)
            # Productivity depends on actual hired workers' heterogeneous skills.
            labor_potential[f] = min(need, math.floor(float(s.skills[selected, sec].sum()) * expected_units_per_worker))

        # Resource scarcity: proportional preliminary shares, followed by stable
        # rotating residual allocation. No firm can extract more than exists.
        resource_cost = np.array([resource_intensity(c,f,tech_profiles[f]) for f in range(nf)], dtype=np.int64)
        if c.resource_extraction_fee_cents_per_unit:
            for f in range(nf):
                fee_per_good = (int(resource_cost[f]) *
                                c.resource_extraction_fee_cents_per_unit)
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
                procure(s,c,network,production,procurement)
        if network is not None and network.environment is not None:
            from civitas.environment import finalize_environment
            finalize_environment(s,c,network.environment,production)
        audit_output(s,c,production,automation)
        used_resource = exact_dot(production, resource_cost)
        s.resource -= used_resource
        s.cumulative_resource_extracted = checked_i64(s.cumulative_resource_extracted + used_resource, nonnegative=True, label="cumulative_resource_extracted")
        if c.resource_extraction_fee_cents_per_unit:
            for f in range(nf):
                amount = (int(production[f]) * int(resource_cost[f]) *
                          c.resource_extraction_fee_cents_per_unit)
                if amount:
                    s.transfer("firm", f, "government", 0, amount, "resource_fee")
                    firm_resource_fees[f] = amount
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

        # Labor-income taxes follow payroll. Government starts with zero money.
        tax_revenue = 0
        for h in np.flatnonzero(wages):
            tax = (int(wages[h])*policy_values["tax_rate_bps"]//10000 if "tax_rate_bps" in policy_values else floor_fraction(int(wages[h]), c.tax_rate))
            if tax:
                s.transfer("household", int(h), "government", 0, tax, "wage_tax")
                tax_revenue += tax
                add_at(household_taxes, h, tax)
        transfer_spending = 0
        if active_H and tax_revenue and policy_values.get("transfer_recipient_bps",1)>0:
            budget = (tax_revenue*policy_values["redistribution_bps"]//10000 if "redistribution_bps" in policy_values else floor_fraction(tax_revenue, c.redistribution_share))
            eligible = ((active_H*policy_values["transfer_recipient_bps"]+9999)//10000 if "transfer_recipient_bps" in policy_values else max(1, math.ceil(active_H * c.transfer_recipient_fraction)))
            # Bottom ranked households by gross wage, stable household-ID tie-break.
            recipients = active_ids[np.argsort(wages[active_ids], kind="stable")[:eligible]]
            base, remainder = divmod(budget, eligible)
            for j, h in enumerate(recipients):
                amount = base + (1 if j < remainder else 0)
                if amount:
                    s.transfer("government", 0, "household", int(h), amount, "transfer")
                    transfer_spending += amount
                    add_at(household_income, h, amount)
                    add_at(household_transfers, h, amount)

        if fiscal_config is not None:fiscal_distribute(s,fiscal_config,fiscal_flows,household_transfers,household_income)
        reserve_blocked = 0
        from civitas.budget_demand import incremental_enabled
        incremental = incremental_enabled(c)
        first_served = np.zeros((ns,H), dtype=bool) if incremental else None
        extra_units = extra_cents = extra_unmet = 0
        demand_draws = None
        sector_budgets = None
        if c.budget_demand is not None:
            from civitas.budget_demand import allocate_budgets
            # Same draw order and shapes as the historical market.
            demand_draws = [(self.rng.random(H) < q.demand_probability,
                             self.rng.random(H) < c.buyer_cheapest_probability,
                             self.rng.permutation(H)) for q in c.sectors]
            if not incremental:
                sector_budgets = allocate_budgets(
                    opening_cash=household_opening_assets,
                    disposable_income=wages.astype(object) - household_taxes + household_transfers,
                    available_cash=s.household_cash,
                    eligible=[d[0] for d in demand_draws],
                    weights=[q.price_cents for q in c.sectors],
                    income_bps=c.budget_demand["income_bps"],
                    wealth_bps=c.budget_demand["wealth_bps"])
        # Period draws are fixed-shape for every sector, independent of stock.
        # Unaffordable attempted demands are NOT counted as stock shortages.
        for k, sector in enumerate(c.sectors):
            if demand_draws is None:
                would_buy = (self.rng.random(H) < (sector.demand_probability if needs is None else needs[k])) & active_mask
                prefers_cheapest = self.rng.random(H) < c.buyer_cheapest_probability
                # Preserve historical draw consumption.
                randomized_order = self.rng.permutation(H)
            else:
                would_buy, prefers_cheapest, randomized_order = demand_draws[k]
                would_buy = would_buy & active_mask
            order = randomized_order if c.rationing_order_rule == "random" else range(H)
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
                purchasing_power = (int(s.household_cash[h]) +
                                    (int(s.household_savings[h]) if emergency_access else 0))
                if c.discretionary_cash_reserve_cents:
                    original_power = purchasing_power
                    purchasing_power = consumption_budget(int(s.household_cash[h]), int(s.household_savings[h]),
                        essential=sector.name == c.savings_essential_sector,
                        emergency_access=emergency_access,reserve_cents=c.discretionary_cash_reserve_cents)
                    if all(int(s.prices[f]) > purchasing_power for f in ids) and any(
                            int(s.prices[f]) <= original_power for f in ids):
                        reserve_blocked += 1
                if sector_budgets is not None:
                    purchasing_power = min(purchasing_power, sector_budgets[k][h])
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
                if sector_budgets is not None:
                    # Each unit has the historical independently audited sale
                    # event. Quantity is constrained by actual stock and budget,
                    # not a fixed one-unit ceiling.
                    cheapest = min(int(s.prices[f]) for f in candidates)
                    remaining = purchasing_power
                    for f in candidates:
                        price = int(s.prices[f])
                        quantity = min(int(s.inventory[f]), remaining // price)
                        for _ in range(quantity):
                            s.transfer("household", int(h), "firm", f, price, "sale")
                            add_at(household_purchase_spending, h, price)
                            if s.trace_enabled:
                                s.physical_events.append({"kind": "consumer_sale", "firm": f,
                                    "household": int(h), "units": 1, "basis_cents": 0,
                                    "price_cents": price})
                            s.inventory[f] -= 1
                            add_at(sold, f, 1)
                            add_at(sale_revenues, f, price)
                        remaining -= quantity * price
                    # Only residual affordable demand blocked by stock counts
                    # as unmet units; an unaffordable attempt above remains
                    # a household-sector attempt, as in the legacy metric.
                    if remaining >= cheapest:
                        if any(int(s.inventory[f]) and int(s.prices[f]) <= remaining for f in candidates):
                            raise AssertionError("affordable budget demand failed to clear")
                        add_at(stock_unmet, k, remaining // cheapest)
                    continue
                bought = False
                for f in candidates:
                    price = int(s.prices[f])
                    if s.inventory[f] and purchasing_power >= price:
                        shortfall = max(0, price - int(s.household_cash[h]))
                        if shortfall:
                            if not emergency_access:
                                raise AssertionError("inaccessible saving funded consumer purchase")
                            s.transfer("savings", int(h), "household", int(h), shortfall, "savings_withdrawal")
                            if reserve_policy is not None:
                                add_at(reserve_withdrawals,h,shortfall)
                            purchasing_power = int(s.household_cash[h])
                        s.transfer("household", int(h), "firm", f, price, "sale")
                        add_at(household_purchase_spending, h, price)
                        taken = 0
                        if c.cost_basis_accounting_enabled:
                            taken = allocated_basis(stock_units=int(s.inventory[f]),
                                                    stock_cost_cents=int(s.firm_inventory_basis_cents[f]),
                                                    withdrawn_units=1)
                            s.firm_inventory_basis_cents[f] -= taken
                            add_at(firm_consumption_cogs, f, taken)
                        if s.trace_enabled:
                            s.physical_events.append({"kind": "consumer_sale", "firm": f,
                                                      "household": int(h), "units": 1,
                                                      "basis_cents": int(taken), "price_cents": price})
                        s.inventory[f] -= 1
                        add_at(sold, f, 1)
                        add_at(sale_revenues, f, price)
                        bought = True
                        if incremental:
                            first_served[k,h] = True
                        break
                if not bought:
                    if len(eligible_ids) > len(ids) and any(
                        int(s.inventory[f]) > 0 and int(s.prices[f]) <= purchasing_power
                        for f in eligible_ids if f not in ids
                    ):
                        add_at(missed_quote_opportunities, k, 1)
                    classification_budget = purchasing_power if c.discretionary_cash_reserve_cents else int(s.household_cash[h])
                    if any(int(s.inventory[f]) and int(s.prices[f]) <= classification_budget for f in ids):
                        raise AssertionError("affordable inventory failed to clear")
                    if any(int(s.prices[f]) <= classification_budget for f in ids):
                        add_at(stock_unmet, k, 1)
                    else:
                        add_at(budget_unmet, k, 1)
            add_at(s.cumulative_consumption, k, exact_sum(sold[sector_ids]))
        # Keep one investment implementation; only scheduling is experimental.
        capital_added = 0
        capital_purchases = 0
        investment_imputed_value = 0
        early_investment = (c.capital_maintenance is not None
                            and c.capital_maintenance["investment_before_extras"])

        def invest():
            nonlocal capital_added, capital_purchases, investment_imputed_value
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
                    target = math.ceil(int(desired_output[f]) * (1 + c.capital_target_buffer)
                                       / c.capital_output_per_unit)
                    need = max(0, target - int(s.firm_capital[f]))
                    budget = floor_fraction(int(s.firm_cash[f]), c.capital_investment_budget_share)
                    for supplier in suppliers:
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
                            desired_units = min(need, int(s.inventory[supplier]),
                                                (budget + headroom) // price)
                            shortfall = max(0, desired_units * price - budget)
                            if shortfall:
                                originate(s, f, shortfall, lending_caps, credit_flows,rate_bps=c.credit_rate_at(s.step),
                                          term_periods=c.credit_term_periods if c.credit_interest_bps is not None else None,bank_config=bank_config)
                                budget += shortfall
                        units = min(need, int(s.inventory[supplier]), budget // price)
                        if units <= 0:
                            continue
                        value = units * price
                        if feedback:
                            add_at(capital_external_units if supplier != f else capital_internal_units,
                                   supplier, units)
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
                        need -= units
                        budget -= value

        if early_investment:
            invest()
        if incremental:
            from civitas.budget_demand import extra_budgets
            # Savings are excluded from spendable opening cash. In this
            # restricted mode no savings can move before the end-period deposit.
            budgets = extra_budgets(opening_cash=(reserve_opening_cash if reserve_policy is not None else
                (household_opening_assets - s.household_savings if c.household_savings_rate else household_opening_assets)),
                prior_dividends=s.prior_dividends_cents,
                current_income=wages.astype(object)-household_taxes+household_transfers,
                first_spending=(household_purchase_spending-reserve_withdrawals
                                if reserve_policy is not None else household_purchase_spending),
                available_cash=s.household_cash, eligible=first_served,
                weights=[q.price_cents for q in c.sectors],
                income_bps=c.budget_demand["income_bps"],
                wealth_bps=c.budget_demand["wealth_bps"])
            for k in range(ns):
                ids = [f for f in range(k*nfirm_sector,(k+1)*nfirm_sector) if s.firm_active[f]]
                if not ids:
                    continue
                by_price = sorted(ids, key=lambda f:(int(s.prices[f]),(f+s.step)%nf))
                cheapest = int(s.prices[by_price[0]])
                _, prefers, shuffled = demand_draws[k]
                order = shuffled if c.rationing_order_rule == "random" else range(H)
                sector_extra = 0
                for h in order:
                    remaining = min(int(s.household_cash[h]), budgets[k][h])
                    if remaining < cheapest:
                        continue
                    favorite = ids[(int(h)+s.step)%len(ids)]
                    candidates = (by_price if c.buyer_seller_rule=="cheapest" or
                                  (c.buyer_seller_rule=="mixed" and prefers[h]) else
                                  [favorite]+[f for f in by_price if f!=favorite])
                    for f in candidates:
                        price = int(s.prices[f])
                        quantity = min(int(s.inventory[f]),remaining//price)
                        for _ in range(quantity):
                            s.transfer("household",int(h),"firm",f,price,"sale")
                            add_at(household_purchase_spending,h,price)
                            taken = 0
                            if c.cost_basis_accounting_enabled:
                                taken = allocated_basis(stock_units=int(s.inventory[f]),
                                    stock_cost_cents=int(s.firm_inventory_basis_cents[f]),
                                    withdrawn_units=1)
                                s.firm_inventory_basis_cents[f] -= taken
                                add_at(firm_consumption_cogs,f,taken)
                            if s.trace_enabled:
                                s.physical_events.append(dict(kind="consumer_sale",firm=f,household=int(h),
                                    units=1,basis_cents=int(taken),price_cents=price))
                            s.inventory[f]-=1
                            add_at(sold,f,1)
                            add_at(sale_revenues,f,price)
                        value = quantity*price
                        remaining -= value
                        sector_extra += quantity
                        extra_cents += value
                    if remaining >= cheapest:
                        if any(int(s.inventory[f]) and int(s.prices[f])<=remaining for f in ids):
                            raise AssertionError("affordable discretionary stock failed to clear")
                        unmet = remaining//cheapest
                        add_at(stock_unmet,k,unmet)
                        extra_unmet += unmet
                add_at(s.cumulative_consumption,k,sector_extra)
                extra_units += sector_extra
        if not early_investment:
            invest()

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
        firm_operating_surplus = (sale_revenues.astype(object) + capital_sale_revenues -
                                  firm_wages - firm_resource_fees + procurement.revenues - procurement.purchases)
        firm_profit_proxy = firm_operating_surplus - depreciation_expense_cents
        firm_cost_basis_earnings = (sale_revenues.astype(object) + capital_sale_revenues -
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
            if c.treasury_distribution is None:
                distributed = min(int(s.firm_cash[f]), floor_fraction(max(0, profit), c.dividend_share))
            elif c.treasury_distribution["version"] == 3:
                initial_capital_quote = next(q.price_cents for q in c.sectors if q.name == c.capital_input_sector)
                distributed = capital_treasury_dividend(
                    cash_cents=int(s.firm_cash[f]), principal_cents=int(s.firm_loan_liabilities_cents[f]),
                    contributed_cash_cents=c.initial_firm_cash_cents,
                    contributed_capital_cents=(0 if c.capital_maintenance is not None
                        and not c.capital_maintenance["preserve_contributed_capital"]
                        else c.initial_capital_units_per_firm*initial_capital_quote),
                    inventory_basis_cents=int(s.firm_inventory_basis_cents[f]),
                    capital_basis_cents=int(s.firm_capital_basis_cents[f]),
                    operating_cost_cents=int(firm_wages[f])+int(firm_resource_fees[f]),
                    reserve_periods_bps=c.treasury_distribution["reserve_periods_bps"],
                    surplus_payout_bps=c.treasury_distribution["surplus_payout_bps"])
            else:
                payout = debt_protected_treasury_dividend if payroll_credit else treasury_dividend
                debt = {"principal_cents":int(s.firm_loan_liabilities_cents[f])} if payroll_credit else {}
                distributed = payout(
                    **debt, cash_cents=int(s.firm_cash[f]),
                    contributed_cash_cents=c.initial_firm_cash_cents,
                    operating_cost_cents=int(firm_wages[f]) + int(firm_resource_fees[f]),
                    reserve_periods_bps=c.treasury_distribution["reserve_periods_bps"],
                    surplus_payout_bps=c.treasury_distribution["surplus_payout_bps"],
                )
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

        if incremental:
            s.prior_dividends_cents[:] = household_dividends
        # Savings are non-interest-bearing cash, not bank deposits.
        # When enabled, a prior savings balance can fund a documented
        # bilateral capital-goods loan. A household reserves a fraction of its
        # nonnegative disposable income, bounded by its spendable cash above
        # an explicit liquidity floor. Moves are internal balance transfers.
        savings_deposits = 0
        if c.household_savings_rate:
            net_income = wages.astype(object) - household_taxes + household_transfers + household_dividends
            for h in active_ids:
                h=int(h)
                amount = min(floor_fraction(max(0, int(net_income[h])), c.household_savings_rate),
                             max(0, int(s.household_cash[h]) - c.household_liquidity_floor_cents))
                if reserve_policy is not None:
                    from civitas.reserve_savings import bounded_deposit
                    amount = bounded_deposit(amount, int(s.household_savings[h]),
                                             reserve_policy["target_cents"], int(reserve_withdrawals[h]))
                if amount > 0:
                    s.transfer("household", h, "savings", h, amount, "savings_deposit")
                    savings_deposits += amount
                    if incremental:
                        # Attribute the savings transfer to this period's
                        # dividends first. Persist only the spendable remainder,
                        # never count protected savings as next-period income.
                        s.prior_dividends_cents[h] = max(0, int(s.prior_dividends_cents[h]) - amount)

        if c.firm_lifecycle_enabled:
            close_insolvent(s, credit=credit_flows, flows=lifecycle_flows,
                            cost_basis_enabled=c.cost_basis_accounting_enabled,
                            firms_per_sector=nfirm_sector,priority_rule=c.creditor_priority_rule,
                            credit_term=c.credit_term_periods,scenario=c)
        if bank_config is not None:finish_period(s,bank_config,bank_flows)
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
                              lifecycle_flows.household_distributions+np.array(bank_flows.household_cash_delta,dtype=object)+np.array(fiscal_flows.cash_delta,dtype=object))
        household_actual = s.household_cash.astype(object) + s.household_savings
        household_flow_discrepancy = exact_sum(np.abs(household_actual - household_expected))
        if household_flow_discrepancy:
            raise AssertionError("household cash-flow reconciliation violated")
        firm_expected = (firm_opening_cash.astype(object) + sale_revenues + capital_sale_revenues -
                         firm_wages - firm_resource_fees - capital_purchase_spending -
                         firm_dividend_payments + credit_flows.firm_principal_advanced -
                         credit_flows.firm_principal_repaid - np.array(credit_flows.interest_paid_firm,dtype=object) +
                         lifecycle_flows.firm_contributions -
                         lifecycle_flows.firm_distributions + lifecycle_flows.salvage_cash_received -
                         lifecycle_flows.salvage_cash_paid + procurement.revenues - procurement.purchases)
        firm_flow_discrepancy = exact_sum(np.abs(s.firm_cash - firm_expected))
        if firm_flow_discrepancy:
            raise AssertionError("firm cash-flow reconciliation violated")
        if s.gov_cash != (government_opening_cash + tax_revenue +
                          exact_sum(firm_resource_fees) - transfer_spending + fiscal_flows.issued-fiscal_flows.coupon_paid-fiscal_flows.principal_paid-fiscal_flows.transfer_paid +
                          s.journal.get("firm_liquidation_escheat", {}).get("cents", 0)+s.journal.get("firm_public_dividend", {}).get("cents",0)):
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
                        lifecycle_flows.salvage_basis_sold.astype(object) - lifecycle_flows.input_writeoffs.astype(object))
            firm_book_equity_discrepancy = sum(abs(int(a-b)) for a,b in zip(closing,expected))
            if firm_book_equity_discrepancy:
                raise AssertionError("firm book-equity reconciliation violated")
        # Posted-price adjustment: shortage raises prices, excess stock lowers.
        old_prices = s.prices.copy()
        for f in range(nf):
            if not bool(s.firm_active[f]):
                continue
            sector = c.sectors[f // nfirm_sector]
            prospect = updated_price(
                current=int(s.prices[f]), stock=int(s.inventory[f]),
                units_sold=int(sold[f])+int(procurement.sold[f]),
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
        if feedback:
            # last_sales is the existing persisted lagged forecast signal. Internal
            # conversion is inventory depletion, not a financial sale. Unfulfilled
            # orders are excluded; consumer shortages retain their old meaning.
            add_nonnegative(s.last_sales,capital_external_units)
            add_nonnegative(s.last_sales,capital_internal_units)
        s.last_unmet[:] = stock_unmet
        s.step = checked_i64(s.step + 1, nonnegative=True, label="step")
        if s.firm_registry is not None:
            s.firm_registry.validate(s,c)
        if network is not None or bank_config is not None or fiscal_config is not None:s.validate_dimensions(c)
        s.validate(expected_resources=(s.initial_resource + s.cumulative_resource_regenerated - s.cumulative_resource_extracted))
        expected_stock = (s.cumulative_output.astype(object) - s.cumulative_consumption -
                          s.cumulative_capital_goods_converted -
                          s.cumulative_inventory_liquidated)
        if network is not None:
            expected_stock-=s.network_inputs_used
        observed_stock = np.array([exact_sum(s.inventory[k * nfirm_sector:(k+1)*nfirm_sector]) for k in range(ns)], dtype=object)
        if s.logistics is not None:
            expected_stock-=np.array(s.logistics.wasted,dtype=object)
            observed_stock+=np.array(s.logistics.totals(),dtype=object)
        if not np.array_equal(expected_stock, observed_stock):
            raise AssertionError("physical product identity violated")

        from civitas.metrics import gini, household_equity_values
        disposable_income = wages.astype(object) - household_taxes + household_transfers + household_dividends
        if np.any(disposable_income < 0):
            raise AssertionError("negative household disposable income")
        if exact_sum(disposable_income) != (exact_sum(wages) - tax_revenue +
                                            transfer_spending + dividends+fiscal_flows.transfer_paid):
            raise AssertionError("household income flow identity violated")
        equity = household_equity_values(s, c)
        modeled_net_worth = (s.household_cash.astype(object) + s.household_savings + equity +
                             s.household_loan_assets_cents+np.array(end_h_interest,dtype=object))
        if s.bank is not None:modeled_net_worth+=np.array(s.bank.deposits,dtype=object)+np.array(s.bank.owner_equity(s),dtype=object)
        if s.fiscal is not None:modeled_net_worth+=np.array(s.fiscal.claims(H),dtype=object)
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
            "household_income_tax_cents": exact_sum(household_taxes),
            "household_transfer_income_cents": exact_sum(household_transfers),
            "household_dividend_income_cents": exact_sum(household_dividends),
            "mean_household_modeled_net_worth_cents": (float(modeled_net_worth[active_ids].mean()) if active_H else None),
            "modeled_net_worth_gini": gini(modeled_net_worth[active_ids]),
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
            "government_resource_fee_cents": exact_sum(firm_resource_fees),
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
            "firm_resource_input_fees_cents": exact_sum(firm_resource_fees),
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
            "money_discrepancy_cents": s.total_money() - s.initial_total_money,
            "resource_discrepancy_units": s.initial_resource + s.cumulative_resource_regenerated - s.cumulative_resource_extracted - s.resource,
            "goods_discrepancy_units": exact_sum(np.abs(expected_stock - observed_stock)),
        }
        if feedback:
            metrics.update(capital_external_forecast_units=capital_external_units.tolist(),
                           capital_internal_forecast_units=capital_internal_units.tolist(),
                           capital_feedback_household_sales_units=sold.tolist(),
                           capital_feedback_lagged_units=s.last_sales.tolist())
        if incremental:
            metrics.update(discretionary_extra_units=extra_units, discretionary_extra_spending_cents=extra_cents,
                           discretionary_stock_unmet_units=extra_unmet)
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
        if fiscal_config is not None:
            metrics.update(fiscal_metrics(s,fiscal_flows,fiscal_config))
            metrics.update({'base_money_cents':s.total_money(),'broad_money_cents':s.total_money()-s.gov_cash-(s.bank.reserves-sum(s.bank.deposits) if s.bank is not None else 0)})
        if bank_config is not None:
            metrics.update(bank_metrics(s,bank_flows,bank_config))
            metrics.update({"bank_loan_origination_cents":exact_sum(credit_flows.firm_principal_advanced),
                            "bank_loan_repayment_cents":exact_sum(credit_flows.firm_principal_repaid),
                            "bank_interest_paid_cents":sum(credit_flows.interest_paid_firm)})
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
                net[cid]=exact_sum(production[a:b])-exact_sum(sold[a:b])-int(procurement.used[k])-(
                    int(s.cumulative_inventory_liquidated[k])-int(opening_scrap[k]))-(
                    int(s.cumulative_capital_goods_converted[k])-int(opening_conversion[k]))
                if s.logistics is not None:net[cid]-=s.logistics.wasted[k]-opening_input_waste[k]
            net[catalog.resource]=regenerated-used_resource
            net[catalog.capital]=capital_added-capital_depreciated-lifecycle_flows.capital_scrapped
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
        if s.trace_enabled:
            from civitas.ledger_audit import audit_period
            audit_period(opening_ledger, s, period)
            from civitas.physical_audit import audit_physical_period
            audit_physical_period(opening_physical, s, period, c)
            from civitas.balance_sheet import audit_book_period
            period.book_balance_report = audit_book_period(opening_book, s, period, c)
            from civitas.firm_lifecycle_audit import audit_firm_lifecycle
            audit_firm_lifecycle(opening_active, s, period)
            if opening_registry is not None:
                from civitas.firm_identity_audit import audit_firm_identity
                audit_firm_identity(opening_registry,s,period,scenario=c,opening_cash=opening_ledger.household)
            if c.creditor_priority_rule == 'seniority_pro_rata_v1':
                from civitas.firm_claims_audit import audit_claims_period
                audit_claims_period(opening_book,opening_contracts,s,period,c)
        return period

    def run(self, steps: int | None = None) -> list[Period]:
        count = self.scenario.steps if steps is None else steps
        if type(count) is not int or count < 0:
            raise ValueError("steps must be nonnegative integer")
        return [self.step() for _ in range(count)]
