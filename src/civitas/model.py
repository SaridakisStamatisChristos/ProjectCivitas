"""Versioned scenario definitions and strict validation.

All monetary quantities use integer cents; physical quantities use integer units.
A model time step is one abstract production-and-consumption period, not a
calibrated calendar month.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
import json
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class Sector:
    name: str
    demand_probability: float
    price_cents: int
    wage_cents: int
    productivity: float
    resource_per_unit: int

    @staticmethod
    def from_dict(raw: dict[str, Any]) -> Sector:
        if not isinstance(raw, dict):
            raise ValueError("sector must be a JSON object")
        try:
            return Sector(**raw)
        except TypeError as exc:
            raise ValueError("invalid sector fields") from exc


@dataclass(frozen=True)
class Scenario:
    name: str
    population: int = 10000
    household_size: int = 4
    steps: int = 24
    seed: int = 42
    firms_per_sector: int = 2
    initial_household_cash_cents: int = 15000
    initial_firm_cash_cents: int = 2_000_000
    labor_participation: float = 0.78
    tax_rate: float = 0.0
    redistribution_share: float = 0.90
    transfer_recipient_fraction: float = 0.30
    dividend_share: float = 0.65
    ownership_fraction: float = 0.08
    buyer_cheapest_probability: float = 0.75
    # Market-mechanism ablations; defaults preserve the historical algorithm.
    buyer_seller_rule: str = "mixed"  # mixed | cheapest | favorite
    hiring_expectation_rule: str = "adaptive"  # adaptive | stationary | blended
    rationing_order_rule: str = "random"  # random | household_id
    # Experimental access topology; false/false preserves fully open markets.
    # Regions are immutable labels derived from existing household/firm IDs.
    market_regions: int = 1
    restrict_household_sales: bool = False
    restrict_labor_hiring: bool = False
    # v0.2 experimental access-map and quote-information controls.
    # The defaults reproduce every historical scenario exactly.
    household_region_assignment: str = "modulo"  # modulo | balanced_shuffle
    region_assignment_seed: int = 0
    buyer_price_information: str = "full"  # full | two_quotes
    initial_resource: int = 500_000
    resource_capacity: int = 600_000
    regeneration_rate: float = 0.025
    output_inventory_buffer: float = 0.05
    price_adjustment: float = 0.02
    portfolio_policy: dict[str, Any] | None = None
    investment_policy: dict[str, Any] | None = None
    business_cycle_policy: dict[str, Any] | None = None
    macro_behaviour_policy: dict[str, Any] | None = None
    macro_closure_policy: dict[str, Any] | None = None
    equity_market_policy: dict[str, Any] | None = None
    quote_policy: dict[str, Any] | None = None
    wage_policy: dict[str, Any] | None = None
    price_indices: dict[str, Any] | None = None
    expectation_policy: dict[str, Any] | None = None
    nominal_shocks: list | None = None
    price_update_rule: str = "inventory"  # inventory | affordability_guard
    price_affordability_floor: float = 0.25  # minimum end-period affordable household share for a price increase
    price_floor_cents: int = 1
    transaction_trace: bool = False
    automation_base: float = 0.0
    automation_shock_step: int | None = None
    automation_shock_increase: float = 0.0
    # v0.2 development slice: physical capital is optional for v0.1 parity.
    capital_enabled: bool = False
    initial_capital_units_per_firm: int = 0
    capital_output_per_unit: int = 2
    capital_depreciation_rate: float = 0.04
    capital_investment_budget_share: float = 0.15
    capital_target_buffer: float = 0.10
    capital_input_sector: str = "goods"
    # Opt-in moving-average historical cost and firm book-equity accounting.
    cost_basis_accounting_enabled: bool = False
    # Optional fee transfers firms -> government for physical extraction.
    # Resource units stay in the separate physical conservation ledger.
    resource_extraction_fee_cents_per_unit: int = 0
    # No credit creation: loans transfer existing savings directly to firms.
    credit_enabled: bool = False
    credit_max_principal_per_firm_cents: int = 200_000
    credit_term_periods: int = 4
    credit_interest_bps: int | None = None
    credit_rate_shock_step: int | None = None
    credit_rate_shock_bps: int | None = None
    refinancing_orders: list[dict[str, Any]] | None = None
    integrated_macro_version: int | None = None
    monetary_regime: str = 'fixed_base'
    central_bank_enabled: bool = False
    central_bank_rate_bps: int | None = None
    central_bank_facility: dict[str, Any] | None = None
    central_bank_operations: list[dict[str, Any]] | None = None
    market_rate_policy: dict[str, Any] | None = None
    central_bank_rule: dict[str, Any] | None = None
    open_market_policy: dict[str, Any] | None = None
    deposit_bank_count: int = 1
    deposit_cross_bank_savings: bool = False
    deposit_cross_bank_credit: bool = False
    deposit_prudential: dict[str, Any] | None = None
    deposit_resolution: dict[str, Any] | None = None
    contagion_resolution_rounds: int | None = None
    loan_valuation_marks: list[dict[str, Any]] | None = None
    crisis_protocol: dict[str, Any] | None = None
    deposit_run: dict[str, Any] | None = None
    deposit_funding: dict[str, Any] | None = None
    loan_loss_provision_bps: int = 0
    banking: dict[str, Any] | None = None
    fiscal: dict[str, Any] | None = None
    public_budget: dict[str, Any] | None = None
    tax_policy: dict[str, Any] | None = None
    fiscal_monetary_regime: dict[str, Any] | None = None
    demography: dict[str, Any] | None = None
    life_course: dict[str, Any] | None = None
    geography: dict[str, Any] | None = None
    public_services: dict[str, Any] | None = None
    governance: dict[str, Any] | None = None
    technology: dict[str, Any] | None = None
    social: dict[str, Any] | None = None
    societies: dict[str, Any] | None = None
    credit_repayment_fraction: float = 0.25
    credit_firm_cash_reserve_cents: int = 100_000
    credit_lender_savings_share: float = 0.5
    # Household balances are separate, noninterest-bearing accounts. No credit.
    discretionary_cash_reserve_cents: int = 0  # optional spending reserve, not an asset transfer
    household_savings_rate: float = 0.0
    household_liquidity_floor_cents: int = 0
    savings_emergency_food_enabled: bool = True
    savings_essential_sector: str = "food"
    # Optional fixed-slot firm insolvency and owner-funded restart.
    firm_identity_mode: str = "fixed_slot"  # fixed_slot | legal_entity_v1
    creditor_priority_rule: str = "legacy_fifo"  # legacy_fifo | seniority_pro_rata_v1
    firm_entry_mode: str = "existing_owner"  # existing_owner | incorporation_v1
    incorporation_owner_count: int = 1
    incorporation_max_per_period: int = 1
    incorporation_household_reserve_cents: int = 0
    firm_salvage_enabled: bool = False
    salvage_price_bps: int = 5000
    salvage_buyer_cash_reserve_cents: int = 0
    salvage_max_units_per_buyer: int = 100
    firm_lifecycle_enabled: bool = False
    firm_reentry_enabled: bool = False
    firm_reentry_contribution_cents: int = 0
    # None retains exact legacy initialization; populated by World Genesis only.
    world_genesis: dict[str, Any] | None = None
    commodity_catalog: dict[str, Any] | None = None
    production_network: dict[str, Any] | None = None
    sectors: tuple[Sector, ...] = field(default_factory=lambda: (
        Sector("food", 1.0, 1500, 1400, 1.25, 2),
        Sector("goods", 0.55, 2500, 2300, 1.25, 3),
        Sector("services", 0.30, 4000, 3800, 1.25, 1),
    ))

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Scenario:
        if not isinstance(raw, dict):
            raise ValueError("scenario must be a JSON object")
        allowed = set(cls.__dataclass_fields__)
        extra = set(raw) - allowed - {"schema_version"}
        if extra:
            raise ValueError(f"unknown scenario fields: {sorted(extra)}")
        if type(raw.get("schema_version", 1)) is not int or raw.get("schema_version", 1) != 1:
            raise ValueError("unsupported scenario schema_version")
        values = {k: v for k, v in raw.items() if k != "schema_version"}
        if "sectors" in values:
            if not isinstance(values["sectors"], (list, tuple)):
                raise ValueError("sectors must be a sequence")
            values["sectors"] = tuple(Sector.from_dict(s) for s in values["sectors"])
        try:
            obj = cls(**values)
        except TypeError as exc:
            raise ValueError("invalid scenario fields") from exc
        obj.validate()
        return obj

    @classmethod
    def from_file(cls, path: str | Path) -> Scenario:
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        # Exact legacy config digests/checkpoint JSON must stay unchanged for
        # every pre-Genesis scenario. Omit the optional field when disabled.
        if data["discretionary_cash_reserve_cents"] == 0:
            del data["discretionary_cash_reserve_cents"]
        if data["societies"] is None:
            del data["societies"]
        if data["social"] is None:
            del data["social"]
        if data["technology"] is None:
            del data["technology"]
        if data["governance"] is None:
            del data["governance"]
        if data["public_services"] is None:
            del data["public_services"]
        if data["geography"] is None:
            del data["geography"]
        if data["life_course"] is None:
            del data["life_course"]
        if data["demography"] is None:
            del data["demography"]
        if data["public_budget"] is None:del data["public_budget"]
        if data["tax_policy"] is None:del data["tax_policy"]
        if data["fiscal_monetary_regime"] is None:del data["fiscal_monetary_regime"]
        if data["fiscal"] is None:
            del data["fiscal"]
        if data["open_market_policy"] is None:
            del data["open_market_policy"]
        if data["macro_behaviour_policy"] is None:del data["macro_behaviour_policy"]
        if data["macro_closure_policy"] is None:del data["macro_closure_policy"]
        for field in ("portfolio_policy","investment_policy","business_cycle_policy","equity_market_policy","quote_policy","wage_policy","price_indices","expectation_policy","nominal_shocks"):
            if data[field] is None:del data[field]
        if data["central_bank_rule"] is None:
            del data["central_bank_rule"]
        if data["market_rate_policy"] is None:
            del data["market_rate_policy"]
        if data["central_bank_operations"] is None:
            del data["central_bank_operations"]
        if data["central_bank_facility"] is None:
            del data["central_bank_facility"]
        if data["central_bank_rate_bps"] is None:
            del data["central_bank_rate_bps"]
        if not data["central_bank_enabled"]:
            del data["central_bank_enabled"]
        if data["deposit_funding"] is None:
            del data["deposit_funding"]
        if data["deposit_run"] is None:
            del data["deposit_run"]
        if data["crisis_protocol"] is None:del data["crisis_protocol"]
        if data["loan_valuation_marks"] is None:del data["loan_valuation_marks"]
        if data["contagion_resolution_rounds"] is None:del data["contagion_resolution_rounds"]
        if data["deposit_resolution"] is None:
            del data["deposit_resolution"]
        if data["deposit_prudential"] is None:
            del data["deposit_prudential"]
        if not data["deposit_cross_bank_credit"]:
            del data["deposit_cross_bank_credit"]
        if not data["deposit_cross_bank_savings"]:
            del data["deposit_cross_bank_savings"]
        if data["deposit_bank_count"] == 1:
            del data["deposit_bank_count"]
        if data["loan_loss_provision_bps"] == 0:
            del data["loan_loss_provision_bps"]
        if data["monetary_regime"] == "fixed_base":
            del data["monetary_regime"]
        if data["integrated_macro_version"] is None:
            del data["integrated_macro_version"]
        if data["banking"] is None:
            del data["banking"]
        if data["refinancing_orders"] is None:del data["refinancing_orders"]
        if data["credit_rate_shock_step"] is None:
            del data["credit_rate_shock_step"];del data["credit_rate_shock_bps"]
        if data["credit_interest_bps"] is None:
            del data["credit_interest_bps"]
        if data["production_network"] is None:
            del data["production_network"]
        if data["commodity_catalog"] is None:
            del data["commodity_catalog"]
        if data["world_genesis"] is None:
            del data["world_genesis"]
        if data['firm_entry_mode']=='existing_owner' and data['incorporation_owner_count']==1 and data['incorporation_max_per_period']==1 and data['incorporation_household_reserve_cents']==0:
            for field in ('firm_entry_mode','incorporation_owner_count','incorporation_max_per_period','incorporation_household_reserve_cents'):
                del data[field]
        if not data['firm_salvage_enabled'] and data['salvage_price_bps']==5000 and data['salvage_buyer_cash_reserve_cents']==0 and data['salvage_max_units_per_buyer']==100:
            for field in ('firm_salvage_enabled','salvage_price_bps','salvage_buyer_cash_reserve_cents','salvage_max_units_per_buyer'):
                del data[field]
        if data['creditor_priority_rule'] == 'legacy_fifo':
            del data['creditor_priority_rule']
        if data['firm_identity_mode'] == 'fixed_slot':
            del data['firm_identity_mode']
        # Preserve canonical pre-lifecycle scenario digests.
        if not data["firm_lifecycle_enabled"] and not data["firm_reentry_enabled"]:
            for key in ("firm_lifecycle_enabled", "firm_reentry_enabled",
                        "firm_reentry_contribution_cents"):
                del data[key]
        return {"schema_version": 1, **data}

    def credit_rate_at(self,step:int)->int|None:
        return self.credit_rate_shock_bps if self.credit_rate_shock_step is not None and step>=self.credit_rate_shock_step else self.credit_interest_bps

    def validate(self) -> None:
        if not isinstance(self.sectors, (tuple, list)) or not self.sectors or any(not isinstance(q, Sector) for q in self.sectors):
            raise ValueError("nonempty sequence of Sector definitions required")
        if self.commodity_catalog is not None:
            from civitas.commodities import CommodityCatalog
            catalog=CommodityCatalog.from_dict(self.commodity_catalog)
            catalog.validate_scenario(self)
        if self.production_network is not None:
            from civitas.production_network import ProductionNetwork
            ProductionNetwork.from_scenario(self)
        from civitas.world_genesis import validate_resolved
        validate_resolved(self.world_genesis, self)
        for name in ("population", "steps", "seed", "initial_household_cash_cents",
                     "initial_firm_cash_cents", "initial_resource", "resource_capacity",
                     "initial_capital_units_per_firm", "household_liquidity_floor_cents",
                     "region_assignment_seed", "resource_extraction_fee_cents_per_unit",
                     "credit_max_principal_per_firm_cents", "credit_firm_cash_reserve_cents",
                     "firm_reentry_contribution_cents"):
            value = getattr(self, name)
            if type(value) is not int or value < 0:
                raise ValueError(f"{name} must be a nonnegative integer")
        for name in ("household_size", "firms_per_sector", "price_floor_cents",
                     "capital_output_per_unit", "credit_term_periods"):
            value = getattr(self, name)
            if type(value) is not int or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        for name in ("labor_participation", "tax_rate", "redistribution_share",
                     "transfer_recipient_fraction", "dividend_share", "ownership_fraction",
                     "buyer_cheapest_probability"):
            value = getattr(self, name)
            if type(value) not in (float, int) or not 0 <= value <= 1:
                raise ValueError(f"{name} must be in [0,1]")
        for name in ("regeneration_rate", "output_inventory_buffer", "price_adjustment",
                     "automation_base", "automation_shock_increase",
                     "capital_depreciation_rate", "capital_investment_budget_share",
                     "capital_target_buffer", "price_affordability_floor", "household_savings_rate",
                     "credit_repayment_fraction", "credit_lender_savings_share"):
            value = getattr(self, name)
            if type(value) not in (float, int) or not 0 <= value <= 1:
                raise ValueError(f"{name} must be in [0,1]")
        if type(self.discretionary_cash_reserve_cents) is not int or not 0 <= self.discretionary_cash_reserve_cents <= 2**63-1:
            raise ValueError("discretionary_cash_reserve_cents must be a nonnegative int64")
        if self.discretionary_cash_reserve_cents and self.savings_essential_sector not in {q.name for q in self.sectors}:
            raise ValueError("spending reserve requires a named essential sector")
        if type(self.savings_emergency_food_enabled) is not bool:
            raise ValueError("savings_emergency_food_enabled must be boolean")
        if not isinstance(self.savings_essential_sector, str) or not self.savings_essential_sector:
            raise ValueError("savings_essential_sector must be nonempty string")
        if type(self.cost_basis_accounting_enabled) is not bool:
            raise ValueError("cost_basis_accounting_enabled must be boolean")
        if self.societies is not None:
            from civitas.societies import validate_config as validate_societies
            validate_societies(self.societies,self)
        if self.social is not None:
            from civitas.social import validate_config as validate_social
            validate_social(self.social,self)
        if self.technology is not None:
            from civitas.technology import validate_config as validate_technology
            validate_technology(self.technology,self)
        if self.governance is not None:
            from civitas.governance import validate_config as validate_governance
            validate_governance(self.governance,self)
        if self.public_services is not None:
            from civitas.public_services import validate_config as validate_services
            validate_services(self.public_services,self)
        if self.geography is not None:
            from civitas.geography import validate_config as validate_geography
            validate_geography(self.geography,self)
        if self.life_course is not None:
            from civitas.life_course import validate_config as validate_life_course
            validate_life_course(self.life_course,self)
        if self.demography is not None:
            from civitas.demography import validate_config
            validate_config(self.demography, self)
        from civitas.nominal_economy import validate as validate_nominal
        validate_nominal(self)
        from civitas.portfolio import validate as validate_portfolio
        validate_portfolio(self)
        from civitas.investment_policy import validate as validate_investment
        validate_investment(self)
        from civitas.business_cycle import validate as validate_cycle
        validate_cycle(self)
        from civitas.macro_behaviour import validate as validate_behaviour
        validate_behaviour(self)
        from civitas.macro_closure import validate as validate_closure
        validate_closure(self)
        from civitas.equity_market import validate as validate_equity
        validate_equity(self)
        if self.integrated_macro_version is not None:
            if type(self.integrated_macro_version) is not int or self.integrated_macro_version != 1:
                raise ValueError("unsupported integrated macroeconomic version")
            if not self.transaction_trace or not self.cost_basis_accounting_enabled:
                raise ValueError("integrated macro v1 requires transaction tracing and historical-cost accounting")
            # V1 traces the core economic period. Outer institutions will be
            # admitted only when their financial boundaries are reconciled.
            for field_name in ("demography", "life_course", "geography", "public_services",
                               "governance", "technology", "social", "societies"):
                if getattr(self, field_name) is not None:
                    raise ValueError("integrated macro v1 does not yet support outer institution: " + field_name)
        if (type(self.loan_loss_provision_bps) is not int or not 0<=self.loan_loss_provision_bps<=10000
                or self.loan_loss_provision_bps and self.monetary_regime!="endogenous_deposit_v1"):
            raise ValueError("invalid deposit loan loss provision policy")
        if (type(self.deposit_bank_count) is not int or not 1<=self.deposit_bank_count<=64
                or self.deposit_bank_count!=1 and self.monetary_regime!="endogenous_deposit_v1"):
            raise ValueError("invalid deposit bank count")
        if (type(self.deposit_cross_bank_savings) is not bool
                or self.deposit_cross_bank_savings and (self.deposit_bank_count<2 or self.savings_emergency_food_enabled)):
            raise ValueError("cross-bank savings queue requires multiple banks without immediate emergency withdrawal")
        if (type(self.deposit_cross_bank_credit) is not bool or self.deposit_cross_bank_credit and self.deposit_bank_count<2):
            raise ValueError("cross-bank credit requires multiple deposit banks")
        if self.deposit_funding is not None:
            from civitas.monetary_ledger import bounded
            raw=self.deposit_funding
            if (self.monetary_regime!="endogenous_deposit_v1" or self.deposit_bank_count<2
                    or type(raw) is not dict or set(raw)!={"max_outstanding_minor","term_periods","rate_bps"}):
                raise ValueError("funding requires an explicit multibank contract")
            bounded(raw["max_outstanding_minor"],"funding cap",1)
            bounded(raw["term_periods"],"funding term",1)
            bounded(raw["rate_bps"],"funding rate",0,10000)
        if self.deposit_run is not None:
            from civitas.monetary_ledger import bounded
            raw=self.deposit_run
            if (not self.deposit_cross_bank_savings or type(raw) is not dict
                    or set(raw)!={"step","bank_index","share_bps"}):
                raise ValueError("deposit run requires cross-bank savings and a dated shock")
            bounded(raw["step"],"run step")
            bounded(raw["bank_index"],"run bank",0,self.deposit_bank_count-1)
            bounded(raw["share_bps"],"run share",1,10000)
        if self.deposit_resolution is not None:
            from civitas.monetary_ledger import bounded
            raw=self.deposit_resolution
            if (self.monetary_regime!="endogenous_deposit_v1" or self.deposit_bank_count<2
                    or type(raw) is not dict or set(raw)!={"protected_cap_minor","protection_budget_minor"}):
                raise ValueError("resolution requires an explicit multibank protection policy")
            for key in raw:bounded(raw[key],key)
        if self.crisis_protocol is not None:
            from civitas.crisis_protocol import validate as validate_crisis
            validate_crisis(self)
        if self.loan_valuation_marks is not None:
            from civitas.financial_network import validate_marks
            validate_marks(self)
        if self.contagion_resolution_rounds is not None:
            from civitas.monetary_ledger import bounded
            if self.deposit_resolution is None:raise ValueError("contagion requires a resolution policy")
            bounded(self.contagion_resolution_rounds,"contagion rounds",1,1000)
        if self.deposit_prudential is not None and self.monetary_regime!="endogenous_deposit_v1":
            raise ValueError("prudential policy requires endogenous deposits")
        if (type(self.central_bank_enabled) is not bool or
                self.central_bank_enabled and self.monetary_regime != "endogenous_deposit_v1"):
            raise ValueError("central bank requires explicit endogenous deposit mode")
        if self.central_bank_rate_bps is not None:
            from civitas.central_bank_policy import validate_rate
            validate_rate(self.central_bank_rate_bps)
            if not self.central_bank_enabled:
                raise ValueError("policy rate requires explicit central bank mode")
        if self.central_bank_facility is not None:
            from civitas.central_bank_facility_period import validate_config
            validate_config(self)
        if self.open_market_policy is not None:
            from civitas.open_market_period import validate
            validate(self)
        if self.market_rate_policy is not None:
            from civitas.market_rates import validate
            validate(self)
        if self.central_bank_rule is not None:
            from civitas.monetary_rule import validate
            validate(self)
        if self.central_bank_operations is not None:
            from civitas.central_bank_period import validate_schedule
            validate_schedule(self)
        if self.monetary_regime not in ("fixed_base","endogenous_deposit_v1"):
            raise ValueError("unknown monetary regime")
        if self.monetary_regime == "endogenous_deposit_v1":
            if (self.integrated_macro_version != 1 or self.banking is None
                    or self.fiscal is not None or self.world_genesis is not None
                    or self.firm_identity_mode != "legal_entity_v1"):
                raise ValueError("deposit v1 requires traced deposit-funded legal firms without fiscal bonds or world genesis")
            from civitas.banking import BankConfig
            deposit_cfg=BankConfig.from_dict(self.banking)
            from civitas.deposit_settlement import CreditPolicy
            CreditPolicy.from_scenario(self,deposit_cfg)
            if self.deposit_bank_count>deposit_cfg.owner_count:
                raise ValueError('each deposit bank needs funded owners')
            if (deposit_cfg.deposit_share_bps or deposit_cfg.withdrawal_share_bps
                    or deposit_cfg.withdrawal_shock_step is not None or deposit_cfg.wind_down_step is not None):
                raise ValueError("cash-bank deposit and withdrawal policies are not deposit v1 policies")
        from civitas.public_budget import validate as validate_public_budget
        validate_public_budget(self)
        from civitas.tax_policy import validate as validate_tax_policy
        validate_tax_policy(self)
        from civitas.fiscal_monetary import validate as validate_fiscal_monetary
        validate_fiscal_monetary(self)
        if self.fiscal is not None:
            from civitas.fiscal import FiscalConfig
            FiscalConfig.from_dict(self.fiscal)
        if self.banking is not None:
            from civitas.banking import BankConfig
            bank=BankConfig.from_dict(self.banking)
            if self.credit_interest_bps is None or bank.owner_count>(self.population+self.household_size-1)//self.household_size:
                raise ValueError("banking requires interest credit and funded household investors")
        from civitas.refinancing import validate as validate_refinancing
        validate_refinancing(self)
        if (self.credit_rate_shock_step is None)!=(self.credit_rate_shock_bps is None):
            raise ValueError("rate shock requires step and rate")
        if self.credit_rate_shock_step is not None:
            if self.credit_interest_bps is None or type(self.credit_rate_shock_step) is not int or not 0<=self.credit_rate_shock_step<=2**63-1 or type(self.credit_rate_shock_bps) is not int or not 0<=self.credit_rate_shock_bps<=10000:
                raise ValueError("invalid interest rate shock")
        if self.credit_interest_bps is not None:
            if type(self.credit_interest_bps) is not int or not 0<=self.credit_interest_bps<=10000:
                raise ValueError("interest must be integer basis points in [0,10000]")
            if not self.credit_enabled or self.creditor_priority_rule!="seniority_pro_rata_v1":
                raise ValueError("interest mode requires enabled credit and legal creditor priority")
        if type(self.credit_enabled) is not bool:
            raise ValueError("credit_enabled must be boolean")
        if self.credit_enabled and not (self.cost_basis_accounting_enabled and self.capital_enabled):
            raise ValueError("credit requires both capital and historical-cost accounting")
        if self.credit_enabled and self.credit_max_principal_per_firm_cents <= 0:
            raise ValueError("credit requires a positive principal limit")
        if type(self.capital_enabled) is not bool:
            raise ValueError("capital_enabled must be boolean")
        if not self.capital_enabled and self.initial_capital_units_per_firm:
            raise ValueError("capital endowment requires capital_enabled")
        if type(self.capital_input_sector) is not str or not self.capital_input_sector:
            raise ValueError("capital_input_sector must be nonempty string")
        for field_name, choices in (("buyer_seller_rule", {"mixed", "cheapest", "favorite"}),
                                    ("hiring_expectation_rule", {"adaptive", "stationary", "blended"}),
                                    ("price_update_rule", {"inventory", "affordability_guard"}),
                                    ("rationing_order_rule", {"random", "household_id"})):
            if type(getattr(self, field_name)) is not str or getattr(self, field_name) not in choices:
                raise ValueError(f"{field_name} must be one of {sorted(choices)}")
        if type(self.market_regions) is not int or self.market_regions < 1:
            raise ValueError("market_regions must be a positive integer")
        if self.firms_per_sector % self.market_regions != 0:
            raise ValueError("market_regions must divide firms_per_sector exactly")
        if type(self.household_region_assignment) is not str or self.household_region_assignment not in {"modulo", "balanced_shuffle"}:
            raise ValueError("household_region_assignment must be modulo or balanced_shuffle")
        if type(self.buyer_price_information) is not str or self.buyer_price_information not in {"full", "two_quotes"}:
            raise ValueError("buyer_price_information must be full or two_quotes")
        for field_name in ("restrict_household_sales", "restrict_labor_hiring"):
            if type(getattr(self, field_name)) is not bool:
                raise ValueError(f"{field_name} must be boolean")
        for name in ("firm_lifecycle_enabled", "firm_reentry_enabled"):
            if type(getattr(self, name)) is not bool:
                raise ValueError(f"{name} must be boolean")
        if type(self.firm_identity_mode) is not str or self.firm_identity_mode not in {"fixed_slot","legal_entity_v1"}:
            raise ValueError("invalid firm identity mode")
        if type(self.firm_entry_mode) is not str or self.firm_entry_mode not in {"existing_owner","incorporation_v1"}:
            raise ValueError("invalid firm entry mode")
        for field in ("incorporation_owner_count","incorporation_max_per_period","incorporation_household_reserve_cents"):
            value=getattr(self,field)
            if type(value) is not int or not 0<=value<=(1<<63)-1:
                raise ValueError(f"invalid {field}")
        if self.incorporation_owner_count<1 or self.incorporation_max_per_period<1:
            raise ValueError("incorporation counts must be positive")
        if self.firm_entry_mode=="incorporation_v1":
            if self.creditor_priority_rule!="seniority_pro_rata_v1" or not self.firm_reentry_enabled:
                raise ValueError("incorporation requires opt-in legal priority and enabled entry")
            if self.firm_reentry_contribution_cents<self.incorporation_owner_count:
                raise ValueError("every shareholder must subscribe at least one cent")
        if type(self.firm_salvage_enabled) is not bool:
            raise ValueError("firm_salvage_enabled must be boolean")
        if self.firm_salvage_enabled and self.creditor_priority_rule!="seniority_pro_rata_v1":
            raise ValueError("salvage requires explicit priority and legal identity rules")
        for field in ("salvage_price_bps","salvage_buyer_cash_reserve_cents","salvage_max_units_per_buyer"):
            value=getattr(self,field)
            if type(value) is not int or not 0<=value<=(1<<63)-1:
                raise ValueError(f"invalid {field}")
        if self.salvage_price_bps>10000 or self.salvage_max_units_per_buyer<1:
            raise ValueError("invalid salvage price or bid limit")
        if type(self.creditor_priority_rule) is not str or self.creditor_priority_rule not in {"legacy_fifo","seniority_pro_rata_v1"}:
            raise ValueError("invalid creditor priority rule")
        if self.creditor_priority_rule != "legacy_fifo" and self.firm_identity_mode != "legal_entity_v1":
            raise ValueError("versioned creditor priority requires legal entity mode")
        if self.firm_identity_mode == "legal_entity_v1" and not self.firm_lifecycle_enabled:
            raise ValueError("legal entity registry requires lifecycle accounting")
        if self.firm_reentry_enabled and not self.firm_lifecycle_enabled:
            raise ValueError("firm re-entry requires lifecycle accounting")
        if self.firm_lifecycle_enabled and not self.cost_basis_accounting_enabled:
            raise ValueError("firm lifecycle requires historical-cost accounting")
        if type(self.transaction_trace) is not bool:
            raise ValueError("transaction_trace must be boolean")
        if self.initial_resource > self.resource_capacity:
            raise ValueError("initial_resource cannot exceed resource_capacity")
        # NumPy arrays/checkpoints use signed int64; refuse initial states that
        # could wrap *before* the first accounting invariant is evaluated.
        i64max = (1 << 63) - 1
        if self.population > i64max or self.household_size > i64max or self.firms_per_sector > i64max:
            raise ValueError("population or entity count exceeds signed int64 storage")
        n_households = (self.population + self.household_size - 1) // self.household_size
        n_firms = self.firms_per_sector * len(self.sectors)
        # Bound known dense arrays and owner records before any allocation.
        # The estimate is a lower bound on full process memory, not a RAM promise.
        owner_count = min(n_households, max(1, round(n_households * self.ownership_fraction))) if n_households else 0
        dense_bytes = (self.population * (13 + 8 * len(self.sectors)) + n_households * 24 +
                       n_firms * (65 + 8 * owner_count) + len(self.sectors) * 32)
        if dense_bytes > 512 * 1024 * 1024:
            raise ValueError("scenario dense state estimate exceeds 512 MiB workstation limit")
        if n_firms > (1 << 31) - 1:
            raise ValueError("firm IDs exceed signed int32 employment storage")
        initial_money = (n_households * self.initial_household_cash_cents +
                         n_firms * self.initial_firm_cash_cents +
                         (self.macro_closure_policy or {}).get("opening_treasury_cents", 0))
        initial_capital = n_firms * (self.initial_capital_units_per_firm if self.capital_enabled else 0)
        for label, value in (("initial_total_money", initial_money),
                             ("initial_capital_stock", initial_capital),
                             ("resource_capacity", self.resource_capacity),
                             ("initial_resource", self.initial_resource),
                             ("household_liquidity_floor_cents", self.household_liquidity_floor_cents),
                             ("population", self.population),
                             ("steps", self.steps),
                             ("household_size", self.household_size),
                             ("price_floor_cents", self.price_floor_cents),
                             ("capital_output_per_unit", self.capital_output_per_unit),
                             ("initial_household_cash_cents", self.initial_household_cash_cents),
                             ("initial_firm_cash_cents", self.initial_firm_cash_cents),
                             ("resource_extraction_fee_cents_per_unit", self.resource_extraction_fee_cents_per_unit),
                             ("credit_max_principal_per_firm_cents", self.credit_max_principal_per_firm_cents),
                             ("credit_firm_cash_reserve_cents", self.credit_firm_cash_reserve_cents),
                             ("firm_reentry_contribution_cents", self.firm_reentry_contribution_cents)):
            if value > i64max:
                raise ValueError(f"{label} exceeds signed int64 storage")
        if self.automation_base + self.automation_shock_increase > 1:
            raise ValueError("automation adoption must remain in [0,1]")
        if self.automation_shock_step is not None and (type(self.automation_shock_step) is not int or self.automation_shock_step < 0):
            raise ValueError("automation_shock_step must be a nonnegative step index")
        if not self.sectors or any(type(s.name) is not str for s in self.sectors) or len({s.name for s in self.sectors}) != len(self.sectors):
            raise ValueError("nonempty sectors with unique names required")
        if self.household_savings_rate and self.savings_emergency_food_enabled and self.savings_essential_sector not in {s.name for s in self.sectors}:
            raise ValueError("savings_essential_sector must identify a sector when savings enabled")
        if self.capital_enabled and self.capital_input_sector not in {s.name for s in self.sectors}:
            raise ValueError("capital_input_sector must identify an existing goods sector")
        for sector in self.sectors:
            if (type(sector.name) is not str or not sector.name or
                    type(sector.demand_probability) not in (float, int) or
                    not 0 <= sector.demand_probability <= 1):
                raise ValueError("invalid sector name/probability")
            if type(sector.price_cents) is not int or sector.price_cents < 1:
                raise ValueError("sector price_cents must be a positive integer")
            if type(sector.wage_cents) is not int or sector.wage_cents < 0:
                raise ValueError("sector wage_cents must be nonnegative")
            if type(sector.productivity) not in (int, float) or not 0 < sector.productivity <= 100:
                raise ValueError("sector productivity must be in (0,100]")
            if type(sector.resource_per_unit) is not int or sector.resource_per_unit < 1:
                raise ValueError("sector resource_per_unit must be a positive integer")
            if (sector.price_cents > i64max or sector.wage_cents > i64max or
                    sector.resource_per_unit > i64max):
                raise ValueError("sector numeric parameter exceeds signed int64")
        if self.cost_basis_accounting_enabled and self.capital_enabled:
            k = next((q for q in self.sectors if q.name == self.capital_input_sector), None)
            if k is not None and (k.price_cents * self.initial_capital_units_per_firm * n_firms > i64max):
                raise ValueError("initial historical capital cost basis exceeds signed int64")
