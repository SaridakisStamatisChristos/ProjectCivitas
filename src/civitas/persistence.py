"""Portable checkpoints, recorded metrics, and SQLite experiment metadata."""
from __future__ import annotations
from contextlib import contextmanager, closing
import csv
import math
import os
import re
import tempfile
import zipfile
import hashlib
import json
import platform
from pathlib import Path
import sqlite3
from typing import Any
import numpy as np
from civitas import __version__
from civitas.model import Scenario
from civitas.state import State, LoanContract
from civitas.numeric import exact_sum


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)


def config_digest(c: Scenario) -> str:
    return hashlib.sha256(canonical_json(c.to_dict()).encode()).hexdigest()


# The current local workstation is intentionally bounded; a larger archive
# requires an explicit future format/limit review, not unbounded decompression.
MAX_CHECKPOINT_BYTES = 512 * 1024 * 1024
MAX_CHECKPOINT_MEMBERS = 64
_MEMBER_NAME = re.compile(r"[A-Za-z0-9_]+[.]npy")


def _preflight_checkpoint(source) -> None:
    """Check ZIP/NPY lengths before NumPy can allocate from untrusted headers."""
    try:
        with zipfile.ZipFile(source) as archive:
            members = archive.infolist()
            if not members or len(members) > MAX_CHECKPOINT_MEMBERS:
                raise ValueError("invalid checkpoint member count")
            names = [entry.filename for entry in members]
            if len(set(names)) != len(names):
                raise ValueError("duplicate checkpoint member")
            if sum(entry.file_size for entry in members) > MAX_CHECKPOINT_BYTES:
                raise ValueError("checkpoint uncompressed size exceeds limit")
            for entry in members:
                if (not _MEMBER_NAME.fullmatch(entry.filename) or entry.is_dir() or
                        entry.flag_bits & 1 or entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)):
                    raise ValueError("invalid checkpoint archive member")
                with archive.open(entry) as member:
                    version = np.lib.format.read_magic(member)
                    if version == (1, 0):
                        shape, _, dtype = np.lib.format.read_array_header_1_0(member)
                    elif version == (2, 0):
                        shape, _, dtype = np.lib.format.read_array_header_2_0(member)
                    else:
                        raise ValueError("unsupported checkpoint NPY header version")
                    if dtype.hasobject or dtype.kind not in "biufU" or len(shape) > 2:
                        raise ValueError("unsupported checkpoint array type or rank")
                    if any(dim < 0 for dim in shape):
                        raise ValueError("invalid checkpoint array shape")
                    expected = member.tell() + math.prod(shape) * dtype.itemsize
                    if expected != entry.file_size or expected > MAX_CHECKPOINT_BYTES:
                        raise ValueError("checkpoint NPY shape/length mismatch")
    except (zipfile.BadZipFile, EOFError, OSError) as exc:
        raise ValueError("invalid checkpoint archive") from exc


@contextmanager
def _validated_npz(path: Path):
    with path.open("rb") as source:
        _preflight_checkpoint(source)
        source.seek(0)
        with np.load(source, allow_pickle=False) as arrays:
            yield arrays


def _scalar_int(z, name: str) -> int:
    value = z[name]
    if value.shape != () or value.dtype != np.dtype(np.int64):
        raise ValueError(f"checkpoint scalar {name} must be signed int64")
    return int(value)


def _scalar_string(z, name: str) -> str:
    value = z[name]
    if value.shape != () or value.dtype.kind != "U":
        raise ValueError(f"checkpoint scalar {name} must be Unicode")
    return str(value)


def _strict_json(value: str):
    def pairs(items):
        obj = {}
        for key, item in items:
            if key in obj:
                raise ValueError(f"duplicate JSON key: {key}")
            obj[key] = item
        return obj
    def reject_constant(token):
        raise ValueError(f"nonfinite JSON value: {token}")
    return json.loads(value, object_pairs_hook=pairs, parse_constant=reject_constant)


def _validate_rng(rng: dict) -> None:
    try:
        probe = np.random.PCG64()
        probe.state = rng
    except (TypeError, ValueError, KeyError, OverflowError) as exc:
        raise ValueError("invalid checkpoint PCG64 state") from exc


def _validate_checkpoint_state(scenario: Scenario, state: State) -> None:
    state.validate_dimensions(scenario)
    state.validate(expected_resources=state.initial_resource + state.cumulative_resource_regenerated -
                   state.cumulative_resource_extracted)
    expected = (state.cumulative_output.astype(object) - state.cumulative_consumption -
                state.cumulative_capital_goods_converted - state.cumulative_inventory_liquidated)
    if state.public_assets is not None and scenario.capital_enabled:
        expected[next(i for i,q in enumerate(scenario.sectors) if q.name==scenario.capital_input_sector)]-=state.public_assets['capital_units']
    if scenario.production_network is not None:
        expected-=state.network_inputs_used
    observed = [exact_sum(row) for row in state.inventory.reshape(len(scenario.sectors), scenario.firms_per_sector)]
    if state.logistics is not None:
        expected-=np.array(state.logistics.wasted,dtype=object)
        observed=np.array(observed,dtype=object)+np.array(state.logistics.totals(),dtype=object)
    if not np.array_equal(expected, observed):
        raise ValueError("checkpoint finished-goods conservation violated")


def checkpoint_save(path: str | Path, scenario: Scenario, state: State, rng_state: dict) -> None:
    """Validate and atomically replace a checkpoint; a failed write preserves the prior file."""
    scenario.validate()
    _validate_checkpoint_state(scenario, state)
    _validate_rng(rng_state)
    target = Path(path)
    if target.suffix != ".npz":
        target = Path(str(target) + ".npz")
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".npz", dir=target.parent)
    os.close(fd)
    temporary = Path(temp)
    try:
        _write_checkpoint(temporary, scenario, state, rng_state)
        with temporary.open("rb") as source:
            _preflight_checkpoint(source)
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def _write_checkpoint(path: str | Path, scenario: Scenario, state: State, rng_state: dict) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    owners = state.firm_owner_households
    owner_sizes = np.array([len(o) for o in owners], dtype=np.int64)
    owner_offsets = np.r_[0, np.cumsum(owner_sizes)]
    owner_ids = np.concatenate(owners) if len(owners) else np.array([], dtype=np.int64)
    economic_version=(13 if state.fiscal is not None else
                                            12 if state.bank is not None else
                                            11 if state.next_loan_id is not None else
                                            10 if state.environment is not None else
                                            9 if state.logistics is not None else
                                            8 if scenario.production_network is not None else
                                            7 if state.firm_registry is not None else
                                            6 if scenario.firm_lifecycle_enabled else
                                            5 if scenario.credit_enabled else
                                            (4 if scenario.cost_basis_accounting_enabled else 3))
    base_version=15 if state.governance is not None else 14 if state.demography is not None else economic_version
    technology_version=16 if state.technology is not None else base_version
    np.savez_compressed(
        target, checkpoint_version=np.array(18 if state.deposit_bridge is not None else 17 if state.social is not None else technology_version,dtype=np.int64),
        **({"public_assets_json":np.array(canonical_json(state.public_assets))} if state.public_assets is not None else {}),
        **({"business_cycle_history_json":np.array(canonical_json(state.business_cycle_history))} if state.business_cycle_history is not None else {}),
        **({"behaviour_income_memory_json":np.array(canonical_json(state.behaviour_income_memory))} if state.behaviour_income_memory is not None else {}),
        **({"behaviour_dividend_memory_json":np.array(canonical_json(state.behaviour_dividend_memory))} if state.behaviour_dividend_memory is not None else {}),
        **({"foreign_cash":np.array(state.foreign_cash,dtype=np.int64)} if state.foreign_cash is not None else {}),
        **({"nominal_history_json":np.array(canonical_json(state.nominal_history))} if state.nominal_history is not None else {}),
        **({"deposit_bridge_json":np.array(canonical_json(state.deposit_bridge.to_dict()))} if state.deposit_bridge is not None else {}),
        **({"social_base_version":np.array(technology_version,dtype=np.int64),"social_json":np.array(canonical_json(state.social.to_dict()))} if state.social is not None else {}),
        **({'technology_base_version':np.array(base_version,dtype=np.int64),'technology_json':np.array(canonical_json(state.technology.to_dict()))} if state.technology is not None else {}),
        **({'economic_version':np.array(economic_version,dtype=np.int64),'demography_json':np.array(canonical_json(state.demography.to_dict()))} if state.demography is not None else {}),
        **({'governance_json':np.array(canonical_json(state.governance.to_dict()))} if state.governance is not None else {}),
        software_version=np.array(__version__),
        config_json=np.array(canonical_json(scenario.to_dict())),
        rng_json=np.array(canonical_json(rng_state)),
        step=np.array(state.step, dtype=np.int64),
        gov_cash=np.array(state.gov_cash, dtype=np.int64),
        resource=np.array(state.resource, dtype=np.int64),
        initial_total_money=np.array(state.initial_total_money, dtype=np.int64),
        initial_resource=np.array(state.initial_resource, dtype=np.int64),
        cumulative_resource_extracted=np.array(state.cumulative_resource_extracted, dtype=np.int64),
        cumulative_resource_regenerated=np.array(state.cumulative_resource_regenerated, dtype=np.int64),
        household_of_agent=state.household_of_agent, participation=state.participation,
        skills=state.skills, household_cash=state.household_cash,
        household_savings=state.household_savings,
        firm_cash=state.firm_cash, inventory=state.inventory,
        firm_inventory_basis_cents=state.firm_inventory_basis_cents,
        firm_capital_basis_cents=state.firm_capital_basis_cents,
        household_loan_assets_cents=state.household_loan_assets_cents,
        firm_loan_liabilities_cents=state.firm_loan_liabilities_cents,
        loan_lender_ids=np.array([loan.lender_household for loan in state.loans], dtype=np.int64),
        loan_borrower_ids=np.array([loan.borrower_firm for loan in state.loans], dtype=np.int64),
        loan_principal_cents=np.array([loan.outstanding_cents for loan in state.loans], dtype=np.int64),
        loan_origin_steps=np.array([loan.opened_step for loan in state.loans], dtype=np.int64),
        prices=state.prices, last_sales=state.last_sales,
        last_unmet=state.last_unmet, last_employment=state.last_employment,
        cumulative_output=state.cumulative_output,
        cumulative_consumption=state.cumulative_consumption,
        firm_capital=state.firm_capital,
        cumulative_capital_goods_converted=state.cumulative_capital_goods_converted,
        initial_capital_total=np.array(state.initial_capital_total, dtype=np.int64),
        cumulative_capital_added=np.array(state.cumulative_capital_added, dtype=np.int64),
        cumulative_capital_depreciated=np.array(state.cumulative_capital_depreciated, dtype=np.int64),
        owner_offsets=owner_offsets, owner_ids=owner_ids,
        **({'firm_active': state.firm_active,
            'cumulative_inventory_liquidated': state.cumulative_inventory_liquidated,
            'cumulative_capital_liquidated': np.array(state.cumulative_capital_liquidated, dtype=np.int64)}
           if scenario.firm_lifecycle_enabled or scenario.production_network is not None else {}),
        **({'firm_registry_json':np.array(canonical_json(state.firm_registry.to_dict())),
            'loan_borrower_legal_ids':np.array([loan.borrower_legal_id for loan in state.loans],dtype=np.int64)}
           if state.firm_registry is not None else {}),
        **({'network_inputs_used':state.network_inputs_used} if scenario.production_network is not None else {}),
        **({'logistics_json':np.array(canonical_json(state.logistics.to_dict()))} if state.logistics is not None else {}),
        **({'environment_json':np.array(canonical_json(state.environment.to_dict()))} if state.environment is not None else {}),
        **({'fiscal_json':np.array(canonical_json(state.fiscal.to_dict()))} if state.fiscal is not None else {}),
        **({'bank_json':np.array(canonical_json(state.bank.to_dict()))} if state.bank is not None else {}),
        **({'interest_json':np.array(canonical_json({'next_loan_id':state.next_loan_id,'contracts':[vars(l) for l in state.loans]}))} if state.next_loan_id is not None else {}),
    )


def checkpoint_load(path: str | Path) -> tuple[Scenario, State, dict]:
    with _validated_npz(Path(path)) as z:
        version = _scalar_int(z, "checkpoint_version")
        if version not in (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18):
            raise ValueError("unsupported checkpoint format")
        software_version = _scalar_string(z, "software_version")
        expected_version = {1: "0.1.0", 2: "0.2.0.dev0", 3: __version__, 4: __version__, 5: __version__, 6: __version__, 7: __version__, 8: __version__, 9: __version__, 10: __version__, 11: __version__, 12: __version__, 13: __version__, 14: __version__, 15: __version__, 16: __version__, 17: __version__, 18: __version__}[version]
        historical_economic=3<=version<=13 and software_version in ("0.2.0.dev0","0.2.0rc1") and __version__=="0.4.0rc2"
        historical_society=3<=version<=17 and software_version in ("0.3.0.dev0","0.3.0rc1") and __version__=="0.4.0rc2"
        # Format 18 (the deposit economy) was never in a release. Development builds labelled 0.3.0rc1 wrote it
        # under changing rules, so those files are refused.
        same_model=version>=3 and software_version=="0.4.0rc1" and __version__=="0.4.0rc2"  # rc2 only repaired the package
        if software_version != expected_version and not (historical_economic or historical_society or same_model):
            raise ValueError("checkpoint software version differs; migration required")
        scenario = Scenario.from_dict(_strict_json(_scalar_string(z, "config_json")))
        deposit_mode=version==18
        if deposit_mode!=(scenario.monetary_regime=="endogenous_deposit_v1") or deposit_mode!=("deposit_bridge_json" in z.files):
            raise ValueError("deposit checkpoint regime mismatch")
        if deposit_mode:
            from civitas.deposit_bridge import EngineDepositBridge
            deposit_bridge=EngineDepositBridge.from_dict(_strict_json(_scalar_string(z,"deposit_bridge_json")),scenario)
            version=12
        else:deposit_bridge=None
        social_mode=version==17
        if social_mode!=(scenario.social is not None) or social_mode!=('social_json' in z.files) or social_mode!=('social_base_version' in z.files):raise ValueError('social checkpoint mode mismatch')
        if social_mode:
            from civitas.social import SocialState
            social=SocialState.from_dict(_strict_json(_scalar_string(z,'social_json')))
            version=_scalar_int(z,'social_base_version')
            if version not in (14,15,16):raise ValueError('invalid social base checkpoint')
        else:social=None
        technology_mode=version==16
        if technology_mode!=(scenario.technology is not None) or technology_mode!=('technology_json' in z.files) or technology_mode!=('technology_base_version' in z.files):raise ValueError("technology checkpoint mode mismatch")
        if technology_mode:
            from civitas.technology import TechnologyState
            technology=TechnologyState.from_dict(_strict_json(_scalar_string(z,"technology_json")))
            version=_scalar_int(z,"technology_base_version")
            if version not in range(3,16):raise ValueError("invalid technology base checkpoint")
        else:technology=None
        governance_mode=version==15
        if governance_mode!=(scenario.governance is not None) or governance_mode!=('governance_json' in z.files):raise ValueError('governance checkpoint mode mismatch')
        if governance_mode:
            from civitas.governance import GovernanceState
            governance=GovernanceState.from_dict(_strict_json(_scalar_string(z,'governance_json')))
        else:governance=None
        demographic_mode=version in (14,15)
        if demographic_mode!=(scenario.demography is not None) or demographic_mode!=('demography_json' in z.files) or demographic_mode!=('economic_version' in z.files):raise ValueError('demography checkpoint mode mismatch')
        if demographic_mode:
            from civitas.demography import DemographicState
            demography=DemographicState.from_dict(_strict_json(_scalar_string(z,'demography_json')))
            version=_scalar_int(z,'economic_version')
            if version not in range(3,14):raise ValueError('invalid economic checkpoint version')
        else:demography=None
        fiscal_mode=version==13
        if fiscal_mode!=(scenario.fiscal is not None) or fiscal_mode!=('fiscal_json' in z.files):raise ValueError('fiscal checkpoint mode mismatch')
        if fiscal_mode:
            version=12 if scenario.banking is not None else 11 if scenario.credit_interest_bps is not None else 10 if scenario.production_network is not None and 'environment' in scenario.production_network else 9 if scenario.production_network is not None and 'logistics' in scenario.production_network else 8 if scenario.production_network is not None else 7 if scenario.firm_identity_mode=='legal_entity_v1' else 6 if scenario.firm_lifecycle_enabled else 5 if scenario.credit_enabled else 4 if scenario.cost_basis_accounting_enabled else 3
        bank_mode=version==12
        if bank_mode!=(scenario.banking is not None) or bank_mode!=('bank_json' in z.files):raise ValueError('bank checkpoint mode mismatch')
        interest=version in (11,12)
        if interest!=(scenario.credit_interest_bps is not None) or interest!=("interest_json" in z.files):
            raise ValueError("interest checkpoint mode mismatch")
        if interest:
            version=10 if scenario.production_network is not None and "environment" in scenario.production_network else 9 if scenario.production_network is not None and "logistics" in scenario.production_network else 8 if scenario.production_network is not None else 7
        offsets = z["owner_offsets"]
        ids = z["owner_ids"]
        nf = len(scenario.sectors) * scenario.firms_per_sector
        if (offsets.dtype != np.dtype(np.int64) or offsets.shape != (nf + 1,) or
                ids.dtype != np.dtype(np.int64) or ids.ndim != 1 or offsets[0] != 0 or
                offsets[-1] != len(ids) or np.any(offsets < 0) or
                np.any(offsets[1:] < offsets[:-1])):
            raise ValueError("checkpoint owner offsets/IDs invalid")
        owners = tuple(ids[int(offsets[i]):int(offsets[i+1])].copy() for i in range(len(offsets) - 1))
        fields = ("household_of_agent", "participation", "skills", "household_cash", "firm_cash",
                  "inventory", "prices", "last_sales", "last_unmet", "last_employment",
                  "cumulative_output", "cumulative_consumption")
        arrays = {f: z[f].copy() for f in fields}
        arrays["household_savings"] = (z["household_savings"].copy() if version in (3,4,5,6,7,8,9,10)
                                       else np.zeros(len(arrays["household_cash"]), dtype=np.int64))
        nf = len(scenario.sectors) * scenario.firms_per_sector
        ns = len(scenario.sectors)
        if version in (2, 3, 4, 5, 6, 7, 8, 9, 10):
            arrays["firm_capital"] = z["firm_capital"].copy()
            arrays["cumulative_capital_goods_converted"] = z["cumulative_capital_goods_converted"].copy()
            capital_scalars = dict(initial_capital_total=_scalar_int(z, "initial_capital_total"),
                                   cumulative_capital_added=_scalar_int(z, "cumulative_capital_added"),
                                   cumulative_capital_depreciated=_scalar_int(z, "cumulative_capital_depreciated"))
        else:
            if scenario.capital_enabled:
                raise ValueError("legacy checkpoint cannot enable capital")
            arrays["firm_capital"] = np.zeros(nf, dtype=np.int64)
            arrays["cumulative_capital_goods_converted"] = np.zeros(ns, dtype=np.int64)
            capital_scalars = dict(initial_capital_total=0, cumulative_capital_added=0,
                                   cumulative_capital_depreciated=0)
        if version in (4, 5, 6, 7, 8, 9, 10):
            arrays["firm_inventory_basis_cents"] = z["firm_inventory_basis_cents"].copy()
            arrays["firm_capital_basis_cents"] = z["firm_capital_basis_cents"].copy()
        else:
            if scenario.cost_basis_accounting_enabled:
                raise ValueError("historical-cost checkpoint requires format 4; cannot fabricate missing cost history")
            arrays["firm_inventory_basis_cents"] = np.zeros(nf, dtype=np.int64)
            arrays["firm_capital_basis_cents"] = np.zeros(nf, dtype=np.int64)
        if version in (5, 6, 7, 8, 9, 10):
            loan_fields = ("loan_lender_ids", "loan_borrower_ids", "loan_principal_cents", "loan_origin_steps")
            loan_arrays = [z[name] for name in loan_fields]
            if any(a.dtype != np.dtype(np.int64) or a.ndim != 1 or a.shape != loan_arrays[0].shape for a in loan_arrays):
                raise ValueError("checkpoint loan arrays invalid")
            loans = [LoanContract(int(h), int(f), int(amt), int(step))
                     for h, f, amt, step in zip(z["loan_lender_ids"],
                                                 z["loan_borrower_ids"],
                                                 z["loan_principal_cents"],
                                                 z["loan_origin_steps"], strict=True)]
            arrays["household_loan_assets_cents"] = z["household_loan_assets_cents"].copy()
            arrays["firm_loan_liabilities_cents"] = z["firm_loan_liabilities_cents"].copy()
        else:
            if scenario.credit_enabled:
                raise ValueError("credit checkpoint requires format 5; cannot fabricate loan history")
            loans = []
            arrays["household_loan_assets_cents"] = np.zeros(len(arrays["household_cash"]), dtype=np.int64)
            arrays["firm_loan_liabilities_cents"] = np.zeros(nf, dtype=np.int64)
        if (scenario.production_network is not None)!=(version in (8,9,10)):
            raise ValueError('network scenario requires format 8 or 9')
        if (scenario.production_network is not None and 'environment' in scenario.production_network)!=(version==10):
            raise ValueError('environment requires checkpoint format 10')
        if (scenario.production_network is not None and 'logistics' in scenario.production_network)!=('logistics_json' in z.files) or (version==9 and 'logistics_json' not in z.files):
            raise ValueError("network scenario requires format 8")
        if (scenario.firm_identity_mode == "legal_entity_v1") != ("firm_registry_json" in z.files) or (version==7 and scenario.firm_identity_mode!="legal_entity_v1"):
            raise ValueError("legal identity mode requires checkpoint format 7")
        if scenario.firm_lifecycle_enabled and version not in (6,7,8,9,10):
            raise ValueError("lifecycle-enabled checkpoint requires format 6")
        lifecycle = ({'firm_active': z['firm_active'].copy(),
                      'cumulative_inventory_liquidated': z['cumulative_inventory_liquidated'].copy(),
                      'cumulative_capital_liquidated': _scalar_int(z, "cumulative_capital_liquidated")}
                     if version in (6,7,8,9,10) else {})
        if version in (8,9,10):
            lifecycle['network_inputs_used']=z['network_inputs_used'].copy()
        if version==10:
            from civitas.environment import EnvironmentalState
            lifecycle['environment']=EnvironmentalState.from_dict(_strict_json(_scalar_string(z,'environment_json')))
        if 'logistics_json' in z.files:
            from civitas.logistics import LogisticsState
            lifecycle['logistics']=LogisticsState.from_dict(_strict_json(_scalar_string(z,'logistics_json')))
        if scenario.firm_identity_mode=="legal_entity_v1":
            from civitas.firm_registry import FirmRegistry
            lifecycle['firm_registry']=FirmRegistry.from_dict(_strict_json(_scalar_string(z,'firm_registry_json')))
            legal_ids=z['loan_borrower_legal_ids']
            if legal_ids.dtype!=np.dtype(np.int64) or legal_ids.shape!=(len(loans),):
                raise ValueError('invalid legal loan identity array')
            for loan,firm_id in zip(loans,legal_ids,strict=True):
                loan.borrower_legal_id=int(firm_id)
        if interest:
            raw=_strict_json(_scalar_string(z,"interest_json"))
            if type(raw) is not dict or set(raw)!={"next_loan_id","contracts"} or type(raw["contracts"]) is not list or len(raw["contracts"])!=len(loans) or type(raw["next_loan_id"]) is not int:
                raise ValueError("invalid interest checkpoint")
            enriched=[]
            for old,record in zip(loans,raw["contracts"],strict=True):
                if type(record) is not dict or set(record)!=set(LoanContract.__dataclass_fields__) or any(record[k]!=getattr(old,k) for k in ("lender_household","borrower_firm","outstanding_cents","opened_step","borrower_legal_id")):
                    raise ValueError("interest metadata conflicts with principal checkpoint")
                enriched.append(LoanContract(**record))
            loans=enriched;lifecycle["next_loan_id"]=raw["next_loan_id"]
        if bank_mode:
            from civitas.banking import BankState
            lifecycle['bank']=BankState.from_dict(_strict_json(_scalar_string(z,'bank_json')))
        if fiscal_mode:
            from civitas.fiscal import FiscalState
            lifecycle['fiscal']=FiscalState.from_dict(_strict_json(_scalar_string(z,'fiscal_json')))
        from civitas.nominal_economy import enabled as nominal_enabled
        if nominal_enabled(scenario)!=("nominal_history_json" in z.files):raise ValueError("nominal checkpoint mode mismatch")
        nominal_history=_strict_json(_scalar_string(z,"nominal_history_json")) if nominal_enabled(scenario) else None
        if (scenario.business_cycle_policy is not None)!=("business_cycle_history_json" in z.files):raise ValueError("cycle checkpoint mode mismatch")
        cycle_history=_strict_json(_scalar_string(z,"business_cycle_history_json")) if scenario.business_cycle_policy is not None else None
        income_memory=_strict_json(_scalar_string(z,"behaviour_income_memory_json")) if "behaviour_income_memory_json" in z.files else None
        dividend_memory=_strict_json(_scalar_string(z,"behaviour_dividend_memory_json")) if "behaviour_dividend_memory_json" in z.files else None
        from civitas.macro_behaviour import smoothing as behaviour_smoothing
        if income_memory is not None and behaviour_smoothing(scenario) is None:raise ValueError("income memory without smoothing policy")
        if income_memory is not None and (type(income_memory) is not list or any(type(v) is not int or v<0 for v in income_memory)):raise ValueError("invalid income memory")
        if (scenario.public_budget is not None)!=("public_assets_json" in z.files):raise ValueError("public budget checkpoint mode mismatch")
        public_assets=_strict_json(_scalar_string(z,"public_assets_json")) if scenario.public_budget is not None else None
        state = State(
            foreign_cash=_scalar_int(z,"foreign_cash") if "foreign_cash" in z.files else None,
            public_assets=public_assets,business_cycle_history=cycle_history,behaviour_income_memory=income_memory,behaviour_dividend_memory=dividend_memory,nominal_history=nominal_history,loans=loans, demography=demography, governance=governance, technology=technology, social=social, deposit_bridge=deposit_bridge, **lifecycle,
            step=_scalar_int(z, "step"), gov_cash=_scalar_int(z, "gov_cash"), resource=_scalar_int(z, "resource"),
            initial_total_money=_scalar_int(z, "initial_total_money"),
            initial_resource=_scalar_int(z, "initial_resource"),
            cumulative_resource_extracted=_scalar_int(z, "cumulative_resource_extracted"),
            cumulative_resource_regenerated=_scalar_int(z, "cumulative_resource_regenerated"),
            firm_owner_households=owners, **capital_scalars, **arrays,
        )
        rng = _strict_json(_scalar_string(z, "rng_json"))
        _validate_rng(rng)
    _validate_checkpoint_state(scenario, state)
    return scenario, state, rng


def save_run(directory: str | Path, scenario: Scenario, periods: list,
             *, seed: int, elapsed_seconds: float, initial_step: int = 0) -> dict:
    target = Path(directory)
    target.mkdir(parents=True, exist_ok=True)
    rows = [p.metrics for p in periods]
    (target / "config.json").write_text(json.dumps(scenario.to_dict(), indent=2) + "\n", encoding="utf-8")
    with (target / "metrics.csv").open("w", newline="", encoding="utf-8") as f:
        if rows:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]))
            writer.writeheader()
            for record in rows:
                writer.writerow({k: canonical_json(v) if isinstance(v, dict) or k=="central_bank_operations" else v for k, v in record.items()})
        else:
            f.write("step\n")
    with (target / "journals.jsonl").open("w", encoding="utf-8") as f:
        for p in periods:
            f.write(canonical_json({"step": p.metrics["step"], "entries": p.journal}) + "\n")
    from civitas.orchestration import enabled as orchestration_enabled
    if orchestration_enabled(scenario):
        with (target/'orchestration.jsonl').open('w',encoding='utf-8') as f:
            for period in periods:
                for event in period.orchestration_events:f.write(canonical_json({'step':period.metrics['step'],**event})+'\n')
    if scenario.monetary_regime=="endogenous_deposit_v1":
        with (target/"monetary_transactions.jsonl").open("w",encoding="utf-8") as f:
            for period in periods:
                for event in period.monetary_transactions:f.write(canonical_json({"period":period.metrics["step"],**event})+"\n")
    if scenario.central_bank_enabled:
        with (target/"central_bank_operations.jsonl").open("w",encoding="utf-8") as f:
            for period in periods:
                for operation in period.metrics["central_bank_operations"]:
                    f.write(canonical_json({"step":period.metrics["step"],"operation":operation})+"\n")
    if scenario.societies is not None:
        with (target/'society_transactions.jsonl').open('w',encoding='utf-8') as f:
            for period in periods:
                for event in period.society_transactions:f.write(canonical_json({'step':period.metrics['step'],**event})+'\n')
    if scenario.social is not None:
        with (target/'social_transactions.jsonl').open('w',encoding='utf-8') as f:
            for period in periods:
                for event in period.social_transactions:f.write(canonical_json({'step':period.metrics['step'],**event})+'\n')
    if scenario.technology is not None:
        with (target/'technology_transactions.jsonl').open('w',encoding='utf-8') as f:
            for period in periods:
                for event in period.technology_transactions:f.write(canonical_json({'step':period.metrics['step'],**event})+'\n')
    if scenario.governance is not None:
        with (target/'governance_transactions.jsonl').open('w',encoding='utf-8') as f:
            for period in periods:
                for event in period.governance_transactions:f.write(canonical_json({'step':period.metrics['step'],**event})+'\n')
    if scenario.public_services is not None:
        with (target/'service_transactions.jsonl').open('w',encoding='utf-8') as f:
            for period in periods:
                for event in period.service_transactions:f.write(canonical_json({'step':period.metrics['step'],**event})+'\n')
    if scenario.geography is not None:
        with (target/'migration_transactions.jsonl').open('w',encoding='utf-8') as f:
            for period in periods:
                for event in period.migration_transactions:f.write(canonical_json({'step':period.metrics['step'],**event})+'\n')
    if scenario.life_course is not None:
        with (target/'education_transactions.jsonl').open('w',encoding='utf-8') as f:
            for period in periods:
                for event in period.education_transactions:f.write(canonical_json({'step':period.metrics['step'],**event})+'\n')
    if scenario.demography is not None:
        with (target/'demographic_transactions.jsonl').open('w',encoding='utf-8') as f:
            for period in periods:
                for event in period.demographic_transactions:f.write(canonical_json({'step':period.metrics['step'],**event})+'\n')
    if scenario.transaction_trace:
        if scenario.fiscal is not None:
            with (target/'fiscal_transactions.jsonl').open('w',encoding='utf-8') as f:
                for period in periods:
                    for event in period.fiscal_transactions:f.write(canonical_json({'step':period.metrics['step'],**event})+'\n')
        if scenario.banking is not None:
            with (target/'bank_transactions.jsonl').open('w',encoding='utf-8') as f:
                for period in periods:
                    for event in period.bank_transactions:f.write(canonical_json({'step':period.metrics['step'],**event})+'\n')
        if scenario.credit_interest_bps is not None:
            with (target/"financial_transactions.jsonl").open("w",encoding="utf-8") as f:
                for period in periods:
                    for event in period.financial_transactions:
                        f.write(canonical_json({"step":period.metrics["step"],**event})+"\n")
        with (target / "transactions.jsonl").open("w", encoding="utf-8") as f:
            for period in periods:
                for event in period.transactions:
                    f.write(canonical_json({"step": period.metrics["step"], **event}) + "\n")
        with (target / "noncash_transactions.jsonl").open("w", encoding="utf-8") as f:
            for period in periods:
                for event in period.noncash_transactions:
                    f.write(canonical_json({"step": period.metrics["step"], **event}) + "\n")
        with (target / "physical_transactions.jsonl").open("w", encoding="utf-8") as f:
            for period in periods:
                for event in period.physical_transactions:
                    f.write(canonical_json({"step": period.metrics["step"], **event}) + "\n")
        if scenario.firm_lifecycle_enabled:
            with (target / "firm_lifecycle_transactions.jsonl").open("w", encoding="utf-8") as f:
                for period in periods:
                    for event in period.lifecycle_transactions:
                        f.write(canonical_json({"step": period.metrics["step"], **event}) + "\n")
        if scenario.firm_identity_mode == "legal_entity_v1":
            with (target / "firm_identity_transactions.jsonl").open("w",encoding="utf-8") as f:
                for period in periods:
                    f.write(canonical_json({"step":period.metrics["step"],"slot_to_legal_id":period.firm_period_ids,
                                             "transitions":period.firm_identity_transactions})+"\n")
        with (target / "book_balance_reports.jsonl").open("w", encoding="utf-8") as f:
            for period in periods:
                if period.book_balance_report is None:
                    raise ValueError("traced period is missing independently audited book balance")
                f.write(canonical_json(period.book_balance_report) + "\n")
    meta = {
        "model_version": __version__, "config_sha256": config_digest(scenario),
        "scenario": scenario.name, "seed": seed, "initial_step": initial_step,
        "completed_steps": len(rows), "elapsed_wall_seconds": elapsed_seconds,
        "python": platform.python_version(), "numpy": np.__version__,
        "platform": platform.platform(), "last_metrics": rows[-1] if rows else None,
        "caveat": "Artificial model outcomes, not real-world predictions. Wall time is nondeterministic.",
    }
    (target / "metadata.json").write_text(json.dumps(meta, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    with closing(sqlite3.connect(target / "experiments.sqlite3")) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS runs (run_id INTEGER PRIMARY KEY, scenario TEXT NOT NULL, seed INTEGER NOT NULL, config_sha256 TEXT NOT NULL, model_version TEXT NOT NULL, steps INTEGER NOT NULL, elapsed_seconds REAL NOT NULL, metadata_json TEXT NOT NULL)")
        db.execute("INSERT INTO runs (scenario,seed,config_sha256,model_version,steps,elapsed_seconds,metadata_json) VALUES (?,?,?,?,?,?,?)",
                   (scenario.name, seed, config_digest(scenario), __version__, len(rows), elapsed_seconds, canonical_json(meta)))
    return meta
