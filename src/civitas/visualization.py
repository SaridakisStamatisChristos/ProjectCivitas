"""Scientific reporting from sealed records, never from invented observations."""
from __future__ import annotations

import csv
import json
import math
from pathlib import Path
from typing import Any

from civitas import sdk
from civitas.commodities import CommodityCatalog
from civitas.experiments import (atomic_json, compile_plan, estimate, read_json,
    unseal, verify_cell, verify_suite, cell_path)
from civitas.model import Scenario

# These labels describe simulator quantities, not GDP, CPI or empirical data.
SCALAR_UNITS = {
    "macro_market_turnover_ratio": "market cash purchases / mean broad money per model period",
    "macro_nominal_gross_output_quote_cents": "model cents at execution quotes / period (not realized receipts)",
    "macro_nominal_final_use_ex_inventory_cents": "model cents of final use excluding inventory change / period",
    "macro_reference_gross_output_cents": "fixed reference-price model cents / period",
    "macro_reference_net_output_cents": "fixed reference-price output less intermediate use / period",
    "macro_reference_net_after_goods_losses_cents": "fixed reference-price output less intermediate use and goods losses / period",
    "cross_region_trade_count": "merchandise transfers / period",
    "cross_region_migrants": "persons moved / period",
    "cross_region_knowledge_exchanges": "cross-region adoptions started / period",
    "social_edges": "undirected social links",
    "social_mean_degree": "links per living person",
    "social_isolates": "unconnected living persons",
    "social_links_added": "links added / period",
    "social_links_removed": "links removed / period",
    "social_links_denied": "denied link requests / period",
    "social_referrals_available": "household-sector peer referrals",
    "social_peer_quotes": "peer-mediated quote substitutions / period",
    "technology_deployed_firms": "legal firms with adopted technique",
    "technology_deployed_output_units": "model output bundle quanta / period",
    "technology_total_employed": "persons employed in production, R&D or training",
    "technology_total_employment_rate": "fraction of modeled labor force including research/training",
    "technology_disposable_income_gini": "household Gini including research/training wages",
    "technology_adoptions_started": "adoption starts / period",
    "technology_adoptions_denied": "adoption denials / period",
    "technology_adoptions_completed": "completed adoptions / period",
    "technology_adoptions_cancelled": "cancelled adoptions / period",
    "technology_active_adopters": "active adopting legal firms",
    "technology_training_workers": "person-periods of training",
    "research_successes": "successful research attempts / period",
    "research_failures": "failed research attempts / period",
    "research_denied": "unfunded or ineligible attempts / period",
    "research_workers": "person-periods of research labor",
    "research_capital_services": "capital unit-periods reserved for research",
    "research_resource_units": "primary resource quanta consumed / period",
    "technology_known": "available technique revisions",
    "technology_released": "technique releases / period",
    "technology_release_denied": "unsuccessful releases / period",
    "organization_investor_firms": "active firms",
    "organization_cooperative_firms": "active firms",
    "organization_public_firms": "active firms",
    "organization_votes": "eligible ballots cast / period",
    "production_units": "model output bundle quanta / period",
    "consumption_units": "model purchased bundle quanta / period",
    "quoted_price_mean_cents": "model cents / posted bundle (mean quote, not CPI)",
    "transaction_weighted_price_cents": "model cents / purchased bundle (weighted quote)",
    "resource_stock": "model resource quanta",
    "capital_stock_units": "model capital quanta",
    "total_inventory_units": "model inventory bundle quanta",
    "employment_rate": "fraction of modeled labor force",
    "unemployment_rate": "fraction of modeled labor force",
    "labor_participation_rate": "fraction of modeled population",
    "firm_cash_share": "fraction of base money",
    "household_cash_share": "fraction of base money",
    "automation_adoption": "modeled automation fraction",
    "income_gini": "household Gini coefficient",
    "disposable_income_gini": "household Gini coefficient",
    "modeled_net_worth_gini": "household Gini coefficient",
    "liquid_wealth_gini": "household Gini coefficient",
    "household_monetary_assets_gini": "household Gini coefficient",
    "firm_active_count": "firm count",
    "firm_liquidations": "firms / period",
    "firm_reentries": "firms / period",
    "firm_incorporations": "firms / period",
    "legal_firms_created_total": "cumulative firm count",
    "legal_firms_closed_total": "cumulative firm count",
    "population": "person count",
    "households": "household count",
    "pending_shipments": "shipment count",
}
TYPED_FIELDS = {"cohort_skill_mean","cohort_skill_sd","public_service_sessions","population_by_region","production_by_sector","consumption_by_sector","intermediate_inputs_used",
                "environment_stocks","environment_extracted","environment_regenerated",
                "environment_emitted","environment_sunk","commodity_opening_balances",
                "commodity_closing_balances","input_waste_cumulative"}
AGGREGATES = {"production_units","consumption_units","total_inventory_units",
              "quoted_price_mean_cents","transaction_weighted_price_cents"}

def metric_unit(c: Scenario, metric: str) -> str:
    """Reject ambiguous typed-unit aggregation; preserve physical quantum scales."""
    field, sep, key = metric.partition(":")
    cat = CommodityCatalog.from_dict(c.commodity_catalog) if c.commodity_catalog is not None else None
    def commodity_unit(cid: str) -> str:
        q=cat.commodity(cid)
        unit=cat.unit(q.unit)
        return f"{cid}: storage quanta of {unit.id} ({unit.dimension}, scale {unit.numerator}/{unit.denominator})"
    if sep:
        if not key or field not in TYPED_FIELDS:
            raise ValueError("unsupported component metric")
        if field in {"cohort_skill_mean","cohort_skill_sd"}:
            if c.life_course is None or key not in {"child","adult","older"}:raise ValueError("unknown cohort")
            return "dimensionless synthetic skill index"
        if field=="public_service_sessions":
            if c.public_services is None or key not in {s["name"] for s in c.public_services.get("services",[])}:raise ValueError("unknown public service")
            return "person-sessions / period"
        if field=="population_by_region":
            if c.geography is None or key not in {str(i) for i in range(c.market_regions)}:raise ValueError("unknown geography region")
            return "living persons (model count)"
        if field in {"production_by_sector","consumption_by_sector"}:
            names=[s.name for s in c.sectors]
            if key not in names:
                raise ValueError("unknown sector")
            return (commodity_unit(cat.sector_outputs[names.index(key)]) if cat else
                    f"{key}: model bundle quanta") + " / period"
        if cat is None:
            raise ValueError("typed commodity metric requires a commodity catalog")
        suffix=" / period" if field in {"intermediate_inputs_used","environment_extracted",
                "environment_regenerated","environment_emitted","environment_sunk"} else ""
        return commodity_unit(key)+suffix
    if field in TYPED_FIELDS:
        raise ValueError("select an explicit metric:component")
    if cat is not None:
        if field in AGGREGATES:
            units={cat.commodity(cid).unit for cid in cat.sector_outputs}
            if len(units)>1:
                raise ValueError("aggregate metric incompatible with mixed commodity units")
            u=cat.unit(next(iter(units)))
            # Nonfungible goods remain a model-defined sum of stored counts.
            return SCALAR_UNITS[field]+f"; convention across nonfungible goods ({u.id}, {u.dimension}, scale {u.numerator}/{u.denominator})"
        if field=="resource_stock":
            return commodity_unit(cat.resource)
        if field=="capital_stock_units":
            return commodity_unit(cat.capital)
    if field in SCALAR_UNITS:
        return SCALAR_UNITS[field]
    if field in {'institution_elections','institution_proposals_submitted','institution_proposals_rejected','institution_policies_enacted','institution_policies_rejected','institution_projects_executed'}:return 'institutional events / period'
    if field in {'institution_votes','institution_eligible','institution_abstentions'}:return 'person-election counts / period'
    if field in {'institution_effective_tax_rate_bps','institution_effective_redistribution_bps'}:return 'basis points (enacted rate, absent before enactment)'
    if field=='institution_project_resource_units':return commodity_unit(cat.resource)+' / period' if cat else 'primary resource quanta / period'
    if field=='institution_project_service_units':return 'abstract public project service units / period'
    if field in {'demography_children','demography_working_age','demography_older','demography_births','demography_deaths','education_completed','education_unfunded','education_capacity_denied'}:return 'persons or person-sessions (model count)'
    if field in {'demography_estates','demography_formations','demography_dissolutions'}:return 'household accounts (model count)'
    if field in {'housing_occupied','housing_unserved'}:return 'households / period'
    if field=='public_service_denied':return 'person-sessions denied / period'
    if field=='public_service_resource_units':return commodity_unit(cat.resource)+' / period' if cat else 'model resource quanta / period'
    if field=='migration_people':return 'persons moved / period'
    if field=='migration_denied':return 'household move requests / period'
    if field=='migration_resource_units':return commodity_unit(cat.resource)+' / period' if cat else 'model resource quanta / period'
    if field in {'mean_living_skill','living_skill_sd'}:return 'dimensionless synthetic skill index'
    # Monetary fields use explicit suffix conventions in engine metrics.
    if field.endswith("_cents"):
        return "model cents (book values where explicitly labeled)"
    raise ValueError("unknown metric unit: "+metric)

def _value(row: dict, metric: str) -> int | float | None:
    field, sep, key = metric.partition(":")
    value=row.get(field)
    if sep:
        if value is not None and not isinstance(value,dict):
            raise ValueError("component metric is not a mapping")
        value=None if value is None else value.get(key)
    if value is not None and (type(value) not in (int,float) or not math.isfinite(value)):
        raise ValueError("metric must be finite scalar numeric or undefined")
    return value

def _point(step: int, values: list[int|float|None]) -> dict[str, Any]:
    summary=estimate(values)
    band=summary["approximate_mc95"]
    return dict(step=step,mean=summary["mean"],n=summary["n"],missing=summary["missing"],
                sample_sd=summary["sample_sd"],mc95_low=band[0] if band else None,
                mc95_high=band[1] if band else None)

def _compatible(units: list[str]) -> str:
    if not units or len(set(units))!=1:
        raise ValueError("incompatible measurement units across arms")
    return units[0]

def require_common_reference(scenarios, metric):
    """Fixed-reference volumes are comparable only under the same basket."""
    if not metric.startswith("macro_reference_"):
        return
    contracts = [(tuple((s.name,s.price_cents) for s in c.sectors),c.commodity_catalog)
                 for c in scenarios]
    if contracts and any(contract != contracts[0] for contract in contracts[1:]):
        raise ValueError("incompatible fixed-reference price basket or commodity units")


def from_runs(directories: list[str|Path], metric: str) -> dict[str,Any]:
    if not directories:
        raise ValueError("at least one run is required")
    records=[sdk.inspect_run(p) for p in directories]
    scenarios=[Scenario.from_dict(r["scenario"]) for r in records]
    require_common_reference(scenarios,metric)
    units=[metric_unit(c,metric) for c in scenarios]
    series=[]
    for r in records:
        m=r["manifest"]
        series.append(dict(label=r["metadata"]["scenario"]+" · "+m["run_id"][:10],
            id=m["run_id"],runtime_matches=r["current_runtime_matches"],
            points=[_point(row["step"],[_value(row,metric)]) for row in r["observations"]]))
    return dict(metric=metric,unit=_compatible(units),series=series,
                limitation="Single-run trajectories; missing observations are gaps, not zeros. Synthetic model, not empirical evidence.")

def from_suite(directory: str|Path, metric: str, *, historical: bool=False) -> dict[str,Any]:
    root=Path(directory)
    report=verify_suite(root,require_current=not historical)
    meta=unseal(read_json(root/"manifest.json"))
    groups={}
    units=[]
    cells=compile_plan(meta["plan"])
    require_common_reference([cell.scenario for cell in cells],metric)
    for cell in cells:
        units.append(metric_unit(cell.scenario,metric))
        record=verify_cell(cell_path(root,cell),cell,meta)
        groups.setdefault(cell.group,[]).append(record)
    series=[]
    for group, records in groups.items():
        by_period={}
        for record in records:
            for row in record["periods"]:
                by_period.setdefault(row["step"],{})[record["cell"]["seed"]]=_value(row,metric)
        seeds=sorted(r["cell"]["seed"] for r in records)
        points=[_point(step,[vals.get(seed) for seed in seeds]) for step,vals in sorted(by_period.items())]
        factors=records[0]["cell"]["factors"]
        label=json.dumps(factors,sort_keys=True,ensure_ascii=False) if factors else "base"
        series.append(dict(id=group,label=label,points=points))
    return dict(metric=metric,unit=_compatible(units),series=series,
                experiment_id=report["experiment_id"],runtime_matches=report["current_runtime_matches"],
                limitation="Means across seeds; approximate normal 95% Monte Carlo intervals, not empirical uncertainty. Missing values excluded; n and missing retained. Different horizon lengths are not extrapolated.")

def export_data(report: dict, destination: str|Path) -> Path:
    path=Path(destination)
    if path.exists():
        raise ValueError("output already exists")
    if path.suffix.lower()==".json":
        atomic_json(path,report)
    elif path.suffix.lower()==".csv":
        path.parent.mkdir(parents=True,exist_ok=True)
        fields=["series_id","label","metric","unit","step","mean","n","missing","sample_sd","mc95_low","mc95_high"]
        with path.open("x",encoding="utf-8",newline="") as stream:
            writer=csv.DictWriter(stream,fieldnames=fields)
            writer.writeheader()
            for s in report["series"]:
                for p in s["points"]:
                    writer.writerow(dict(series_id=s["id"],label=s["label"],metric=report["metric"],unit=report["unit"],**p))
    else:
        raise ValueError("data export must be CSV or JSON")
    return path

def render(report: dict, destination: str|Path) -> Path:
    """Render a PNG or SVG with an explicitly headless optional backend."""
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    path=Path(destination)
    if path.suffix.lower() not in (".png",".svg") or path.exists():
        raise ValueError("figure must be a new PNG or SVG")
    figure=Figure(figsize=(10,6),layout="constrained")
    FigureCanvasAgg(figure)
    ax=figure.subplots()
    def number(x):
        return math.nan if x is None else x
    any_values=False
    for series in report["series"]:
        pts=series["points"]
        xs=[p["step"] for p in pts]
        ys=[number(p["mean"]) for p in pts]
        any_values |= any(math.isfinite(v) for v in ys)
        line,=ax.plot(xs,ys,marker="o",markersize=3,label=series["label"])
        lo=[number(p["mc95_low"]) for p in pts]
        hi=[number(p["mc95_high"]) for p in pts]
        if any(math.isfinite(v) for v in lo):
            ax.fill_between(xs,lo,hi,color=line.get_color(),alpha=.18)
    ax.set(title=report["metric"].replace("_"," "),xlabel="Abstract model period",ylabel=report["unit"])
    ax.grid(alpha=.22)
    if report["series"]:
        ax.legend(fontsize="small")
    if not any_values:
        ax.text(.5,.5,"No defined observations",transform=ax.transAxes,ha="center")
    figure.supxlabel("Synthetic model; shaded bands, when present: approximate seed Monte Carlo 95% intervals.",fontsize=8)
    path.parent.mkdir(parents=True,exist_ok=True)
    figure.savefig(path,dpi=150)
    return path
