"""Contiguous agent data, mutable economic state and exact ledger transfers."""
from __future__ import annotations
from dataclasses import dataclass, field
import numpy as np
from civitas.numeric import I64_MAX, checked_i64, exact_sum, integer
from civitas.firm_registry import FirmRegistry
from civitas.logistics import LogisticsState
from civitas.environment import EnvironmentalState
from civitas.banking import BankState
from civitas.fiscal import FiscalState


@dataclass
class LoanContract:
    lender_household: int
    borrower_firm: int
    outstanding_cents: int
    opened_step: int
    borrower_legal_id: int | None = None
    instrument_id: int | None = None
    original_cents: int = 0
    term_periods: int = 0
    rate_bps: int = 0
    interest_cents: int = 0
    interest_remainder: int = 0
    last_accrual_step: int = 0


@dataclass
class State:
    step: int
    household_of_agent: np.ndarray
    participation: np.ndarray
    skills: np.ndarray
    household_cash: np.ndarray
    household_savings: np.ndarray
    firm_cash: np.ndarray
    firm_capital: np.ndarray
    firm_inventory_basis_cents: np.ndarray
    firm_capital_basis_cents: np.ndarray
    household_loan_assets_cents: np.ndarray
    firm_loan_liabilities_cents: np.ndarray
    loans: list[LoanContract]
    gov_cash: int
    inventory: np.ndarray
    prices: np.ndarray
    resource: int
    initial_total_money: int
    initial_resource: int
    firm_owner_households: tuple[np.ndarray, ...]
    last_sales: np.ndarray
    last_unmet: np.ndarray
    last_employment: np.ndarray
    cumulative_output: np.ndarray
    cumulative_consumption: np.ndarray
    cumulative_capital_goods_converted: np.ndarray
    initial_capital_total: int = 0
    cumulative_capital_added: int = 0
    cumulative_capital_depreciated: int = 0
    cumulative_resource_extracted: int = 0
    cumulative_resource_regenerated: int = 0
    # Journals store summarized transaction categories, not personal trajectories.
    journal: dict[str, dict[str, int]] = field(default_factory=dict)
    trace_enabled: bool = False
    transaction_events: list[dict] = field(default_factory=list)
    noncash_events: list[dict] = field(default_factory=list)
    physical_events: list[dict] = field(default_factory=list)

    # Existing firm IDs are reused only after liquidation; fixed slot count.
    firm_active: np.ndarray = field(default_factory=lambda: np.empty(0, dtype=np.bool_))
    cumulative_inventory_liquidated: np.ndarray = field(default_factory=lambda: np.empty(0, dtype=np.int64))
    cumulative_capital_liquidated: int = 0
    lifecycle_events: list[dict] = field(default_factory=list)
    firm_registry: FirmRegistry | None = None
    firm_identity_events: list[dict] = field(default_factory=list)
    network_inputs_used: np.ndarray = field(default_factory=lambda: np.empty(0,dtype=np.int64))
    logistics: LogisticsState | None = None
    environment: EnvironmentalState | None = None
    next_loan_id: int | None = None
    financial_events: list[dict] = field(default_factory=list)
    bank: BankState | None = None
    bank_events: list[dict] = field(default_factory=list)
    fiscal: FiscalState | None = None
    fiscal_events: list[dict] = field(default_factory=list)
    demography: object | None = None
    governance: object | None = None
    technology: object | None = None
    social: object | None = None
    deposit_bridge: object | None = field(default=None, repr=False)
    nominal_history: list | None = field(default=None, repr=False)
    business_cycle_history: list | None = field(default=None, repr=False)
    behaviour_income_memory: list | None = field(default=None, repr=False)
    behaviour_dividend_memory: list | None = field(default=None, repr=False)
    foreign_cash: int | None = field(default=None, repr=False)  # external sector's deposit
    public_assets: dict | None = field(default=None, repr=False)

    def active_households(self):
        if self.demography is None:
            return np.arange(len(self.household_cash), dtype=np.int64)
        return self.demography.active_households()

    def firm_interest(self,f:int)->int:
        return sum(l.interest_cents for l in self.loans if l.borrower_firm==f) if self.next_loan_id is not None else 0

    def household_interest(self,h:int)->int:
        return sum(l.interest_cents for l in self.loans if l.lender_household==h) if self.next_loan_id is not None else 0

    def interest_balances(self):
        h=[0]*len(self.household_cash);f=[0]*len(self.firm_cash)
        if self.next_loan_id is not None:
            for l in self.loans:
                if l.lender_household>=0:h[l.lender_household]+=l.interest_cents
                f[l.borrower_firm]+=l.interest_cents
        return h,f

    def input_basis(self,firm:int)->int:
        return self.logistics.owned_basis(firm) if self.logistics is not None else 0

    def __post_init__(self) -> None:
        if len(self.firm_active) == 0:
            self.firm_active = np.ones(len(self.firm_cash), dtype=np.bool_)
        if len(self.cumulative_inventory_liquidated) == 0:
            self.cumulative_inventory_liquidated = np.zeros(len(self.cumulative_output), dtype=np.int64)

    def total_money(self) -> int:
        if self.deposit_bridge is not None:
            return self.deposit_bridge.money()["base_minor"]
        return (exact_sum(self.household_cash) + exact_sum(self.household_savings) +
                exact_sum(self.firm_cash) + int(self.gov_cash)+(self.foreign_cash or 0)+(self.bank.reserves if self.bank is not None else 0))

    def transfer(self, source: str, source_id: int, dest: str, dest_id: int,
                 amount: int, reason: str) -> None:
        """Atomic conserved transfer. Mutates nothing on invalid transaction."""
        amount = integer(amount, label="transfer amount")
        if amount < 0:
            raise ValueError("transfer amount must be nonnegative integer cents")
        if type(reason) is not str or not reason:
            raise ValueError("transfer reason must be a nonempty string")
        if self.deposit_bridge is not None:
            self.deposit_bridge.transfer(self, source, source_id, dest, dest_id, amount, reason)
            return
        def balance(kind: str, idx: int) -> int:
            if isinstance(idx, (bool, np.bool_)) or not isinstance(idx, (int, np.integer)) or idx < 0:
                raise IndexError("account id must be a nonnegative integer")
            if kind == "bank":
                if idx!=0 or self.bank is None:raise IndexError("unknown bank reserve account")
                return self.bank.reserves
            if kind == "government":
                if idx != 0:
                    raise IndexError("government account id must be 0")
                return int(self.gov_cash)
            accounts = {"household": self.household_cash,
                        "savings": self.household_savings,
                        "firm": self.firm_cash}
            if kind not in accounts:
                raise ValueError(f"unknown account kind {kind}")
            if idx >= len(accounts[kind]):
                raise IndexError(f"account {kind}:{idx} out of range")
            return int(accounts[kind][idx])
        available = balance(source, source_id)
        destination_balance = balance(dest, dest_id)
        if amount == 0:
            return
        if available < 0 or destination_balance < 0:
            raise ValueError("cannot transfer from or to an invalid negative balance")
        if available < amount:
            raise ValueError(f"insufficient funds: {source}:{source_id}, {reason}")
        if source == dest and source_id == dest_id:
            return
        # All stored account balances are serialised as signed int64. Even if
        # the source can pay, crediting an almost-full destination must fail
        # atomically instead of wrapping around in NumPy arithmetic.
        if amount > I64_MAX or destination_balance > I64_MAX - amount:
            raise OverflowError("transfer destination exceeds signed int64")
        if source == "household":
            self.household_cash[source_id] -= amount
        elif source == "savings":
            self.household_savings[source_id] -= amount
        elif source == "firm":
            self.firm_cash[source_id] -= amount
        elif source=="bank":self.bank.reserves-=amount
        else:
            self.gov_cash -= amount
        if dest == "household":
            self.household_cash[dest_id] += amount
        elif dest == "savings":
            self.household_savings[dest_id] += amount
        elif dest == "firm":
            self.firm_cash[dest_id] += amount
        elif dest=="bank":self.bank.reserves+=amount
        else:
            self.gov_cash += amount
        v = self.journal.setdefault(reason, {"cents": 0, "count": 0})
        v["cents"] += amount
        v["count"] += 1
        if self.trace_enabled:
            self.transaction_events.append({"source": source, "source_id": source_id,
                                            "destination": dest, "destination_id": dest_id,
                                            "cents": amount, "reason": reason})

    def validate_dimensions(self, scenario, *, history: bool = True) -> None:
        """Check every persisted array and all ID domains against the schema."""
        from civitas.nominal_economy import validate_history
        validate_history(self,scenario)
        from civitas.business_cycle import validate_history as validate_cycle_history
        validate_cycle_history(self,scenario)
        from civitas.public_budget import validate_state as validate_public_assets
        validate_public_assets(self,scenario)
        if (self.deposit_bridge is not None)!=(scenario.monetary_regime=="endogenous_deposit_v1"):
            raise ValueError("deposit bridge regime mismatch: experimental attachment requires explicit scenario regime")
        from civitas.foreign import policy as foreign_policy
        if (self.foreign_cash is None) != (foreign_policy(scenario) is None):
            raise ValueError("foreign sector differs from scenario")
        n, ns = scenario.population, len(scenario.sectors)
        h = (n + scenario.household_size - 1) // scenario.household_size
        if (scenario.demography is None) != (self.demography is None):
            raise ValueError('demography checkpoint mode mismatch')
        if self.demography is not None:
            n, h = len(self.demography.birth_steps), len(self.demography.heirs)
        nf = ns * scenario.firms_per_sector
        specs = {
            "household_of_agent": ((n,), np.int64), "participation": ((n,), np.bool_),
            "skills": ((n, ns), np.float64), "last_employment": ((n,), np.int32),
            "firm_active": ((nf,), np.bool_),
        }
        for name in ("household_cash", "household_savings", "household_loan_assets_cents"):
            specs[name] = ((h,), np.int64)
        for name in ("firm_cash", "firm_capital", "firm_inventory_basis_cents", "firm_capital_basis_cents",
                     "firm_loan_liabilities_cents", "inventory", "prices", "last_sales"):
            specs[name] = ((nf,), np.int64)
        for name in ("last_unmet", "cumulative_output", "cumulative_consumption",
                     "cumulative_capital_goods_converted", "cumulative_inventory_liquidated"):
            specs[name] = ((ns,), np.int64)
        for name, (shape, dtype) in specs.items():
            a = getattr(self, name)
            if not isinstance(a, np.ndarray) or a.shape != shape or a.dtype != np.dtype(dtype):
                raise ValueError(f"checkpoint/state dimensions or dtype invalid: {name}")
        expected_network_shape=(ns,) if scenario.production_network is not None else (0,)
        if (not isinstance(self.network_inputs_used,np.ndarray) or
                self.network_inputs_used.dtype!=np.dtype(np.int64) or
                self.network_inputs_used.shape!=expected_network_shape or np.any(self.network_inputs_used<0)):
            raise ValueError("invalid network cumulative input consumption")
        buffered=scenario.production_network is not None and "logistics" in scenario.production_network
        if (self.logistics is not None)!=buffered:
            raise ValueError("logistics state differs from scenario")
        if self.logistics is not None:self.logistics.validate(self,scenario)
        environmental=scenario.production_network is not None and 'environment' in scenario.production_network
        if (self.environment is not None)!=environmental:raise ValueError('environment state differs from scenario')
        if environmental:
            from civitas.environment import EnvironmentalContract
            self.environment.validate(EnvironmentalContract.from_scenario(scenario))
        if (self.fiscal is not None)!=(scenario.fiscal is not None):raise ValueError('fiscal state differs from scenario')
        if self.fiscal is not None:
            from civitas.fiscal import FiscalConfig
            self.fiscal.validate(self,FiscalConfig.from_dict(scenario.fiscal))
        if (self.bank is not None)!=(scenario.banking is not None):raise ValueError('bank state differs from scenario')
        if self.bank is not None:
            from civitas.banking import BankConfig
            self.bank.validate(self,BankConfig.from_dict(scenario.banking))
            if self.deposit_bridge is not None:
                network=self.deposit_bridge.network
                if self.deposit_bridge.ledger.schema_version!=(3 if scenario.firm_reentry_enabled else 2):
                    raise ValueError("deposit legal registration mode differs from scenario")
                if self.deposit_bridge.central_bank_enabled!=scenario.central_bank_enabled:
                    raise ValueError("central bank mode differs from scenario")
                if scenario.central_bank_enabled:
                    from civitas.monetary_rule import validate_history
                    validate_history(self,scenario)
                    if history:  # replays the whole journal; see Simulation.history_audit_every
                        from civitas.central_bank_period import audit_history
                        audit_history(self,scenario)
                if (self.deposit_bridge.funding_state is not None)!=(scenario.deposit_funding is not None):
                    raise ValueError("interbank funding policy mismatch")
                if self.deposit_bridge.cross_bank_credit!=scenario.deposit_cross_bank_credit:
                    raise ValueError("cross-bank credit policy mismatch")
                if self.deposit_bridge.cross_bank_savings!=scenario.deposit_cross_bank_savings:
                    raise ValueError("cross-bank savings policy mismatch")
                if (1 if network is None else len(network.banks))!=scenario.deposit_bank_count:
                    raise ValueError("deposit bank count differs from scenario")
        if (self.next_loan_id is not None)!=(scenario.credit_interest_bps is not None):
            raise ValueError("interest mode differs from scenario")
        if np.any(self.household_of_agent < 0) or np.any(self.household_of_agent >= h):
            raise ValueError("agent household ID out of range")
        if self.demography is not None:
            self.demography.validate(self, scenario)
        if (self.social is None)!=(scenario.social is None):raise ValueError('social checkpoint mode mismatch')
        if self.social is not None:self.social.validate(self,scenario)
        if (self.technology is None)!=(scenario.technology is None):raise ValueError('technology checkpoint mode mismatch')
        if self.technology is not None:self.technology.validate(self,scenario)
        if (self.governance is None)!=(scenario.governance is None):raise ValueError('governance checkpoint mode mismatch')
        if self.governance is not None:self.governance.validate(self,scenario)
        if scenario.geography is not None:
            from civitas.geography import validate_state as validate_geography
            validate_geography(self,scenario)
        if np.any(self.last_employment < -1) or np.any(self.last_employment >= nf):
            raise ValueError("employment firm ID out of range")
        if not np.isfinite(self.skills).all() or np.any(self.skills < 0) or np.any(self.skills > 100):
            raise ValueError("skills must be finite and in [0,100]")
        if len(self.firm_owner_households) != nf:
            raise ValueError("owner registry dimensions do not match firms")
        for owners in self.firm_owner_households:
            if (not isinstance(owners, np.ndarray) or owners.dtype != np.dtype(np.int64) or owners.ndim != 1 or
                    np.any(owners < 0) or np.any(owners >= h) or len(np.unique(owners)) != len(owners)):
                raise ValueError("invalid or duplicate owner registry IDs")
        if (self.firm_registry is not None) != (scenario.firm_identity_mode == "legal_entity_v1"):
            raise ValueError("state identity mode differs from scenario")
        if self.firm_registry is not None:
            self.firm_registry.validate(self, scenario)
        if self.resource > scenario.resource_capacity or self.initial_resource > scenario.resource_capacity:
            raise ValueError("resource stock exceeds scenario capacity")

    def validate(self, expected_resources: int | None = None) -> None:
        for name in ("step", "gov_cash", "resource", "initial_total_money", "initial_resource",
                     "initial_capital_total", "cumulative_capital_added", "cumulative_capital_depreciated",
                     "cumulative_resource_extracted", "cumulative_resource_regenerated", "cumulative_capital_liquidated"):
            checked_i64(getattr(self, name), label=name, nonnegative=True)
        if self.foreign_cash is not None:checked_i64(self.foreign_cash,label="foreign_cash",nonnegative=True)
        for name in ("household_cash", "household_savings", "firm_cash", "firm_capital",
                     "firm_inventory_basis_cents", "firm_capital_basis_cents", "household_loan_assets_cents",
                     "firm_loan_liabilities_cents", "inventory", "prices", "last_sales", "last_unmet",
                     "cumulative_output", "cumulative_consumption", "cumulative_capital_goods_converted",
                     "cumulative_inventory_liquidated"):
            value = getattr(self, name)
            if not isinstance(value, np.ndarray) or value.ndim != 1 or value.dtype != np.dtype(np.int64):
                raise ValueError(f"{name} must be a one-dimensional signed-int64 array")
            if np.any(value < 0):
                raise AssertionError(f"negative {name}")
        if not np.isfinite(self.skills).all():
            raise ValueError("nonfinite agent skills")
        if (len(self.firm_active) != len(self.firm_cash) or
                len(self.cumulative_inventory_liquidated) != len(self.cumulative_output) or
                self.cumulative_capital_liquidated < 0 or
                (self.cumulative_inventory_liquidated < 0).any()):
            raise AssertionError("invalid firm lifecycle arrays")
        if any(not bool(self.firm_active[f]) and
               any(int(a[f]) for a in (self.firm_cash, self.inventory, self.firm_capital,
                                       self.firm_inventory_basis_cents,
                                       self.firm_capital_basis_cents,
                                       self.firm_loan_liabilities_cents)) for f in range(len(self.firm_cash))):
            raise AssertionError("inactive firm retains assets or liabilities")
        if (self.household_cash < 0).any() or (self.household_savings < 0).any() or (self.firm_cash < 0).any() or self.gov_cash < 0:
            raise AssertionError("negative monetary account")
        if ((self.firm_inventory_basis_cents < 0).any() or (self.firm_capital_basis_cents < 0).any()):
            raise AssertionError("negative historical cost basis")
        if (self.inventory == 0).any() and np.any(self.firm_inventory_basis_cents[self.inventory == 0] != 0):
            raise AssertionError("zero inventory cannot carry historical cost")
        if (self.firm_capital == 0).any() and np.any(self.firm_capital_basis_cents[self.firm_capital == 0] != 0):
            raise AssertionError("zero physical capital cannot carry historical cost")
        if ((self.household_loan_assets_cents < 0).any() or
                (self.firm_loan_liabilities_cents < 0).any()):
            raise AssertionError("negative loan claim or liability")
        claims = [0] * len(self.household_loan_assets_cents)
        debts = [0] * len(self.firm_loan_liabilities_cents)
        ids=set()
        if self.next_loan_id is not None:checked_i64(self.next_loan_id,nonnegative=True,label="loan counter")
        for contract in self.loans:
            if self.next_loan_id is not None:
                values=(contract.instrument_id,contract.original_cents,contract.term_periods,contract.rate_bps,
                        contract.interest_cents,contract.interest_remainder,contract.last_accrual_step)
                if (any(type(v) is not int for v in values) or
                    not 0<=contract.instrument_id<self.next_loan_id or contract.instrument_id in ids or
                    not 0<contract.outstanding_cents<=contract.original_cents<=I64_MAX or
                    not 1<=contract.term_periods<=I64_MAX or not 0<=contract.rate_bps<=10000 or
                    not 0<=contract.interest_cents<=I64_MAX or not 0<=contract.interest_remainder<10000 or
                    contract.last_accrual_step!=max(contract.opened_step,self.step-1) or
                    (self.step-contract.opened_step>contract.term_periods and not
                     (self.deposit_bridge is not None and self.deposit_bridge.cross_bank_credit))):
                    raise ValueError("invalid interest contract or duplicate instrument")
                ids.add(contract.instrument_id)
            elif (contract.instrument_id is not None or any((contract.original_cents,contract.term_periods,contract.rate_bps,
                    contract.interest_cents,contract.interest_remainder,contract.last_accrual_step))):
                raise ValueError("legacy contract carries interest terms")
            if not ((contract.lender_household==-1 if self.bank is not None else 0 <= contract.lender_household < len(claims)) and
                    0 <= contract.borrower_firm < len(debts) and
                    type(contract.outstanding_cents) is int and contract.outstanding_cents > 0 and
                    type(contract.opened_step) is int and 0 <= contract.opened_step <= self.step):
                raise AssertionError("invalid outstanding loan contract")
            if self.firm_registry is not None:
                if (type(contract.borrower_legal_id) is not int or
                        self.firm_registry.resolve(contract.borrower_legal_id) != contract.borrower_firm):
                    raise ValueError("loan references stale legal firm")
            elif contract.borrower_legal_id is not None:
                raise ValueError("legacy loan cannot carry a legal entity ID")
            if contract.lender_household>=0:claims[contract.lender_household] += contract.outstanding_cents
            debts[contract.borrower_firm] += contract.outstanding_cents
        for balances in self.interest_balances():
            for v in balances:checked_i64(v,nonnegative=True,label='interest claim balance')
        if (claims != [int(x) for x in self.household_loan_assets_cents] or
                debts != [int(x) for x in self.firm_loan_liabilities_cents]):
            raise AssertionError("bilateral credit asset/liability imbalance")
        if (self.firm_capital < 0).any():
            raise AssertionError("negative firm physical capital")
        if (exact_sum(self.firm_capital) != self.initial_capital_total +
                self.cumulative_capital_added - self.cumulative_capital_depreciated -
                self.cumulative_capital_liquidated):
            raise AssertionError("physical capital stock identity violated")
        if (self.cumulative_capital_goods_converted < 0).any():
            raise AssertionError("negative converted goods total")
        if exact_sum(self.cumulative_capital_goods_converted) != self.cumulative_capital_added:
            raise AssertionError("capital goods conversion identity violated")
        if (self.inventory < 0).any() or self.resource < 0:
            raise AssertionError("negative physical stock")
        if self.deposit_bridge is not None:
            self.deposit_bridge.audit(self)
        # M3.1 only reclassifies the original issuer liabilities. The treasury
        # issuer account is outside the monetary base; it is not lost money.
        treasury=self.deposit_bridge.treasury_balance() if self.deposit_bridge is not None else 0
        issued=self.deposit_bridge.issuer_net_issuance() if self.deposit_bridge is not None else 0
        if self.total_money()+treasury != self.initial_total_money+issued:
            raise AssertionError("unexplained monetary balance change")
        if expected_resources is not None and self.resource != expected_resources:
            raise AssertionError("unexplained resource stock change")
        if (self.prices < 1).any():
            raise AssertionError("invalid price")
