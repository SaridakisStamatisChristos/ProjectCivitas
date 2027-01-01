"""Measure how far a CIVITAS run is from an observed real economy.

The report compares a run's period metrics with sourced targets (by default the
euro area, ``euro_area_targets_v1.json``). It is a diagnostic: it never changes
the simulation, never forces an outcome and never turns a gap into a pass.

Every row has one status:

* ``inside`` / ``outside`` -- measured and compared with the predeclared band;
* ``undefined`` -- the model quantity has a zero denominator or a missing price;
* ``not_modelled`` -- the mechanism does not exist in the run;
* ``not_comparable`` -- units cannot yet be mapped honestly;
* ``unsourced`` -- the target has no sourced value.

Stylized facts report ``holds``, ``violated`` or ``insufficient``.
"""
from __future__ import annotations

import json
import math
from importlib import resources
from statistics import fmean, pstdev

STATUSES = ("inside", "outside", "undefined", "not_modelled", "not_comparable", "unsourced")


def load_targets(path=None) -> dict:
    """Load a target file; the packaged euro-area file by default."""
    if path is None:
        text = resources.files("civitas").joinpath("euro_area_targets_v1.json").read_text("utf-8")
    else:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    data = json.loads(text)
    validate_targets(data)
    return data


def validate_targets(data: dict) -> None:
    """Reject a target file whose values lack provenance or whose bands are malformed."""
    if data.get("schema_version") != 1:
        raise ValueError("unsupported target schema")
    sources, raw = data["sources"], data["raw"]
    for name, row in raw.items():
        if row.get("source") not in sources or not isinstance(row.get("value"), (int, float)):
            raise ValueError(f"raw value {name} lacks a source or numeric value")
    for name, row in data["targets"].items():
        if row.get("value", 0) is None:
            if not row.get("reason"):
                raise ValueError(f"unsourced target {name} must state a reason")
            continue
        if "derive" in row:
            for part in row["derive"]:
                if part not in raw and part not in ("absorption", "annual_gdp", "gdp_percent"):
                    raise ValueError(f"target {name} derives from unknown {part}")
        elif row.get("source") not in sources:
            raise ValueError(f"target {name} lacks a source")
        lo, hi = row["band"]
        if not lo < hi:
            raise ValueError(f"target {name} has an empty band")
    for src in data["stylized_facts"]["source"]:
        if src not in sources:
            raise ValueError("stylized fact source missing")


def target_value(data: dict, name: str):
    """Observed value of a target, deriving ratios from raw aggregates."""
    row = data["targets"][name]
    if "derive" not in row:
        return row.get("value")
    raw = {k: v["value"] for k, v in data["raw"].items()}
    raw["absorption"] = (raw["household_consumption_q2_2026_eur_bn"] + raw["government_consumption_q2_2026_eur_bn"]
                         + raw["gfcf_q2_2026_eur_bn"] + raw["inventory_change_q2_2026_eur_bn"])
    raw["annual_gdp"] = 4 * raw["gdp_q2_2026_eur_bn"]
    raw["gdp_percent"] = 100.0
    num, den = row["derive"]
    return raw[num] / raw[den]


def _ratio(num, den):
    if den == 0:
        return None, "zero denominator"
    return num / den, None


def _sum(rows, key):
    return sum(int(r[key]) for r in rows)


def measure(periods: list[dict], *, periods_per_year: int = 4) -> dict:
    """Model-side quantities from a window of period metric dictionaries.

    Returns ``{name: (value or None, reason or None)}``. A reason of
    ``"not modelled"`` or ``"not comparable"`` is carried through to the status.
    """
    if not periods:
        raise ValueError("empty measurement window")
    if type(periods_per_year) is not int or periods_per_year <= 0:
        raise ValueError("periods_per_year must be a positive integer")
    out = {}
    nominal_keys = ("macro_nominal_consumption_cents", "macro_nominal_government_consumption_cents",
                    "fiscal_public_wages_cents", "macro_external_capital_purchase_cents",
                    "macro_own_capital_conversion_quote_cents", "macro_nominal_government_investment_cents")
    need = ("macro_reference_consumption_cents", "macro_reference_capital_formation_cents",
            "macro_reference_inventory_change_cents")
    if all(k in periods[0] for k in nominal_keys):
        # National-accounts convention: government final consumption includes the
        # compensation of public employees (non-market output), not only purchased
        # goods. Nominal values; inventory change is excluded (no nominal measure;
        # euro-area inventory change is about 0.3% of absorption).
        homes = sum(int(r.get("housing_purchases_cents", 0)) for r in periods)  # investment in national accounts
        c = _sum(periods, "macro_nominal_consumption_cents") - homes
        g = _sum(periods, "macro_nominal_government_consumption_cents") + _sum(periods, "fiscal_public_wages_cents")
        i = (_sum(periods, "macro_external_capital_purchase_cents") + _sum(periods, "macro_own_capital_conversion_quote_cents")
             + _sum(periods, "macro_nominal_government_investment_cents")) + homes
        absorption = c + g + i
        out["consumption_share_of_absorption"] = _ratio(c, absorption)
        out["government_consumption_share_of_absorption"] = _ratio(g, absorption)
        out["investment_share_of_absorption"] = _ratio(i, absorption)
    elif all(k in periods[0] for k in need):
        c, i, inv = (_sum(periods, k) for k in need)
        # Scenarios without public purchases report no government-consumption key:
        # their government final consumption is genuinely zero, not missing.
        g = sum(int(r.get("macro_reference_government_consumption_cents", 0)) for r in periods)
        absorption = c + g + i + inv
        out["consumption_share_of_absorption"] = _ratio(c, absorption)
        out["government_consumption_share_of_absorption"] = _ratio(g, absorption)
        out["investment_share_of_absorption"] = _ratio(i, absorption)
    else:
        for k in ("consumption_share_of_absorption", "government_consumption_share_of_absorption",
                  "investment_share_of_absorption"):
            out[k] = (None, "not modelled")

    rates = [(int(r["total_unemployed"]), int(r["labor_force"])) for r in periods if "total_unemployed" in r]
    if not rates:
        rates = [(int(r["labor_force"]) - int(r["employed"]), int(r["labor_force"])) for r in periods]
    if any(lf <= 0 for _, lf in rates):
        out["unemployment_rate"] = (None, "zero labour force")
    else:
        out["unemployment_rate"] = (fmean(u / lf for u, lf in rates), None)

    nominal = _sum(periods, "macro_nominal_final_use_ex_inventory_cents") if \
        "macro_nominal_final_use_ex_inventory_cents" in periods[0] else None
    final = periods[-1]
    annual = None
    if nominal is not None:
        # GDP includes the value added of government, measured by its wage bill (ESA 2010),
        # as the expenditure shares above already do. Stocks are compared with output of the
        # latest year, the convention of the sourced ratios; a window mean would overstate
        # them whenever nominal output grows.
        def output(rows):
            return _sum(rows, "macro_nominal_final_use_ex_inventory_cents") + sum(
                int(r.get("fiscal_public_wages_cents", 0)) for r in rows)
        nominal, year = output(periods), periods[-periods_per_year:]
        annual = periods_per_year * output(year) / len(year)
    if nominal is not None and "public_cash_statement" in final:
        stmt = [r["public_cash_statement"] for r in periods]
        receipts = sum(sum(s["receipts"].values()) for s in stmt)
        expenses = sum(sum(s["expenses"].values()) + int(s["interest_paid"]) for s in stmt)
        balance = sum(int(r["fiscal_monetary_regime"]["indicators"]["overall_cash_balance"]) for r in periods)
        out["government_revenue_share"] = _ratio(receipts, nominal)
        out["government_expenditure_share"] = _ratio(expenses, nominal)
        out["government_balance_share"] = _ratio(balance, nominal)
        debt = int(final["fiscal_monetary_regime"]["indicators"]["gross_debt"])
        out["government_debt_to_annual_output"] = _ratio(debt, annual)
        # Banks hold what households (standing in for all other holders) do not.
        others = sum(final.get("household_bill_market", {}).get("face_by_household", ()))
        out["government_debt_held_by_mfis_to_annual_output"] = _ratio(debt - others, annual)
    else:
        for k in ("government_revenue_share", "government_expenditure_share", "government_balance_share",
                  "government_debt_to_annual_output", "government_debt_held_by_mfis_to_annual_output"):
            out[k] = (None, "not modelled")

    if annual is not None:
        out["nfc_debt_to_annual_output"] = _ratio(int(final.get("firm_loan_liabilities_cents", 0)), annual)
        out["broad_money_to_annual_output"] = _ratio(int(final["broad_money_cents"]), annual)
        equity = final.get("bank_book_equity_cents")
        out["bank_capital_to_annual_output"] = (None, "not modelled") if equity is None else _ratio(int(equity), annual)
        reserves = final.get("bank_reserves_cents")
        out["bank_reserves_to_annual_output"] = (None, "not modelled") if reserves is None else _ratio(int(reserves), annual)
    else:
        for k in ("nfc_debt_to_annual_output", "broad_money_to_annual_output", "bank_reserves_to_annual_output",
                  "bank_capital_to_annual_output"):
            out[k] = (None, "not modelled")

    keys = ("macro_nominal_gross_output_quote_cents", "macro_intermediate_purchase_cents", "wages_cents")
    if all(k in final for k in keys):
        va = _sum(periods, keys[0]) - _sum(periods, keys[1]) - sum(int(r.get("import_payments_cents", 0)) for r in periods)
        taxes = sum(int(r.get("government_resource_fee_cents", 0)) for r in periods)
        out["nfc_profit_share"] = _ratio(va - _sum(periods, "wages_cents") - taxes, va) if va > 0 else (None, "nonpositive value added")
    else:
        out["nfc_profit_share"] = (None, "not modelled")
    out["household_debt_to_income"] = (None, "not modelled")
    if "macro_disposable_income_less_consumption_cents" in final:
        saving = _sum(periods, "macro_disposable_income_less_consumption_cents") + sum(
            int(r.get("housing_purchases_cents", 0)) for r in periods)  # buying a home is saving
        income = _sum(periods, "disposable_income_total_cents")
        out["household_gross_saving_rate"] = _ratio(saving, income) if income > 0 else (None, "nonpositive disposable income")
    else:
        out["household_gross_saving_rate"] = (None, "not modelled")
    gini = final.get("modeled_net_worth_gini")
    out["household_wealth_gini"] = (None, "undefined Gini") if gini is None else (float(gini), None)

    window = periods[-periods_per_year:]
    if len(window) < periods_per_year:
        out["annual_consumer_inflation"] = (None, "window shorter than one year")
    elif "price_indices" not in window[0]:
        out["annual_consumer_inflation"] = (None, "not modelled")
    else:
        growth, missing = 1.0, False
        for r in window:
            bps = r["price_indices"].get("cpi_inflation_bps")
            if bps is None:
                missing = True
                break
            growth *= 1 + bps / 10000
        out["annual_consumer_inflation"] = (None, "missing CPI period") if missing else (growth - 1, None)
    out["policy_rate_deposit_facility"] = (None, "not comparable")
    return out


def _corr(a, b):
    sa, sb = pstdev(a), pstdev(b)
    if sa == 0 or sb == 0:
        return None
    ma, mb = fmean(a), fmean(b)
    return fmean((x - ma) * (y - mb) for x, y in zip(a, b)) / (sa * sb)


def real_gdp(row):
    """Output at reference prices, net of intermediate goods and imported inputs."""
    return int(row["macro_reference_net_output_cents"]) - int(row.get("macro_reference_imports_cents", 0))


def real_consumption(row):
    return int(row["macro_reference_consumption_cents"]) - int(row.get("housing_reference_cents", 0))


def real_investment(row):
    return int(row["macro_reference_capital_formation_cents"]) + int(row.get("housing_reference_cents", 0))


def stylized_facts(periods: list[dict], minimum_periods: int = 20) -> dict:
    """Business-cycle regularities from reference-price series.

    Volatility ratios use period changes scaled by each series' mean level;
    correlations use first differences (scale-free).
    """
    out = {}
    if len(periods) < minimum_periods + 1:
        reason = f"needs at least {minimum_periods + 1} periods, has {len(periods)}"
        return {k: {"status": "insufficient", "reason": reason} for k in (
            "investment_more_volatile_than_output", "consumption_less_volatile_than_output",
            "employment_procyclical", "unemployment_countercyclical_okun", "investment_procyclical")}

    def diff(xs):
        return [b - a for a, b in zip(xs, xs[1:])]
    y = diff([real_gdp(r) for r in periods])
    i = diff([real_investment(r) for r in periods])
    e = diff([int(r.get("total_employed", r["employed"])) for r in periods])
    u = diff([int(r.get("total_unemployed", int(r["labor_force"]) - int(r["employed"]))) / int(r["labor_force"])
              for r in periods])

    levels = {"output": [real_gdp(r) for r in periods],
              "consumption": [real_consumption(r) for r in periods],
              "investment": [real_investment(r) for r in periods]}

    def relative(name):
        # Volatility facts concern percentage changes: changes are scaled by the
        # series' own mean level (undefined when that mean is not positive).
        mean = fmean(levels[name])
        return None if mean <= 0 else pstdev(diff(levels[name])) / mean

    def ratio_fact(name, want_above):
        ry, rx = relative("output"), relative(name)
        if ry is None or rx is None:
            return {"status": "insufficient", "reason": "nonpositive mean level"}
        if ry == 0:
            return {"status": "insufficient", "reason": "output does not vary"}
        value = rx / ry
        ok = value > 1 if want_above else value < 1
        return {"status": "holds" if ok else "violated", "value": value}

    def corr_fact(series, want_positive):
        value = _corr(y, series)
        if value is None:
            return {"status": "insufficient", "reason": "a series does not vary"}
        ok = value > 0 if want_positive else value < 0
        return {"status": "holds" if ok else "violated", "value": value}
    out["investment_more_volatile_than_output"] = ratio_fact("investment", True)
    out["consumption_less_volatile_than_output"] = ratio_fact("consumption", False)
    out["employment_procyclical"] = corr_fact(e, True)
    out["unemployment_countercyclical_okun"] = corr_fact(u, False)
    out["investment_procyclical"] = corr_fact(i, True)
    return out


def report(periods: list[dict], *, targets=None, periods_per_year: int = 4, warmup: int = 0,
           scenario=None) -> dict:
    """Full gap report for one run. ``warmup`` leading periods are excluded.

    With ``scenario`` given, the per-period central-bank remuneration rate is
    annualised by compounding over ``periods_per_year`` and compared with the
    deposit facility rate; without it that row stays ``not_comparable``.
    """
    data = load_targets() if targets is None else targets
    if type(warmup) is not int or warmup < 0 or warmup >= len(periods):
        raise ValueError("warmup must leave at least one period")
    window = periods[warmup:]
    measured = measure(window, periods_per_year=periods_per_year)
    rate = None if scenario is None else getattr(scenario, "central_bank_rate_bps", None)
    if rate is not None and getattr(scenario, "central_bank_enabled", False):
        measured["policy_rate_deposit_facility"] = ((1 + rate / 10000) ** periods_per_year - 1, None)
    rows = {}
    for name, spec in data["targets"].items():
        observed = target_value(data, name)
        row = {"target": observed, "band": spec.get("band"), "definition": spec.get("model"),
               "source": spec.get("source") or spec.get("derive")}
        if observed is None:
            row.update(status="unsourced", model=None, reason=spec["reason"])
        else:
            value, reason = measured.get(name, (None, "not modelled"))
            row["model"] = value
            if value is None:
                status = ("not_modelled" if reason == "not modelled" else
                          "not_comparable" if reason == "not comparable" else "undefined")
                row.update(status=status, reason=reason)
            else:
                if not math.isfinite(value):
                    raise ValueError(f"non-finite model value for {name}")
                lo, hi = spec["band"]
                row["status"] = "inside" if lo <= value <= hi else "outside"
                row["gap"] = value - observed
        rows[name] = row
    counts = {s: sum(r["status"] == s for r in rows.values()) for s in STATUSES}
    facts = stylized_facts(window, data["stylized_facts"]["minimum_periods"])
    moments = moment_comparison(window)
    return {"schema_version": 1, "economy": data["economy"], "periods_per_year": periods_per_year,
            "warmup": warmup, "periods": len(window), "targets": rows, "counts": counts,
            "stylized_facts": facts, "data_moments": moments,
            "limits": "Diagnostic comparison of a synthetic run with observed aggregates. A gap is a finding, "
                      "not a failure; no row is an empirical validation of CIVITAS."}


def markdown(rep: dict) -> str:
    """Human-readable table of a report."""
    def fmt(v):
        return "—" if v is None else f"{v:.3f}" if isinstance(v, float) else str(v)
    lines = [f"Reality gap vs {rep['economy']}: {rep['periods']} periods after {rep['warmup']} warmup, "
             f"{rep['periods_per_year']} periods per year.", "",
             "| Quantity | Real | Band | Model | Status |", "|---|---|---|---|---|"]
    for name, r in rep["targets"].items():
        band = "—" if not r.get("band") else f"{r['band'][0]}–{r['band'][1]}"
        status = r["status"] + (f" ({r['reason']})" if r.get("reason") and r["status"] != "unsourced" else "")
        lines.append(f"| {name} | {fmt(r['target'])} | {band} | {fmt(r['model'])} | {status} |")
    lines += ["", "| Stylized fact | Value | Status |", "|---|---|---|"]
    for name, f in rep["stylized_facts"].items():
        lines.append(f"| {name} | {fmt(f.get('value'))} | {f['status']} |")
    return "\n".join(lines) + "\n"


# Bands for model-versus-data time-series moments, declared 2026-12-24 before any
# model comparison: roughly half to twice the pre-pandemic data value.
MOMENT_BANDS = {"consumption_rel_vol": (0.3, 1.0), "investment_rel_vol": (2.0, 8.0),
                "corr_y_c": (0.3, 1.0), "corr_y_i": (0.1, 1.0)}


def load_timeseries(path=None) -> dict:
    if path is None:
        text = resources.files("civitas").joinpath("euro_area_timeseries_v1.json").read_text("utf-8")
    else:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    data = json.loads(text)
    n = len(data["periods"])
    if data.get("schema_version") != 1 or any(len(v) != n or min(v) <= 0 for v in data["series"].values()):
        raise ValueError("invalid time-series fixture")
    return data


def data_moments(window: str = "train", data=None) -> dict:
    """Moments of quarterly log growth of observed GDP, consumption and investment."""
    d = load_timeseries() if data is None else data
    a, b = d["windows"][window]
    i, j = d["periods"].index(a), d["periods"].index(b)
    g = {k: [math.log(v[t] / v[t - 1]) for t in range(i, j + 1)] for k, v in d["series"].items()}
    y = g["B1GQ"]
    return dict(consumption_rel_vol=pstdev(g["P31_S14"]) / pstdev(y), investment_rel_vol=pstdev(g["P51G"]) / pstdev(y),
                corr_y_c=_corr(y, g["P31_S14"]), corr_y_i=_corr(y, g["P51G"]))


def model_moments(periods: list[dict]) -> dict:
    """Same moments from a run: growth of reference-price output, consumption, capital formation.

    Log growth needs positive levels; a period with a nonpositive level makes the
    moment undefined (None) rather than silently dropped.
    """
    series = {k: [int(r[f"macro_reference_{k}_cents"]) for r in periods]
              for k in ("net_output", "consumption", "capital_formation")}
    series.update(net_output=[real_gdp(r) for r in periods], consumption=[real_consumption(r) for r in periods],
                  capital_formation=[real_investment(r) for r in periods])
    if len(periods) < 3 or any(min(v) <= 0 for v in series.values()):
        return dict.fromkeys(MOMENT_BANDS)
    g = {k: [math.log(v[t] / v[t - 1]) for t in range(1, len(v))] for k, v in series.items()}
    y = g["net_output"]
    if pstdev(y) == 0:
        return dict.fromkeys(MOMENT_BANDS)
    return dict(consumption_rel_vol=pstdev(g["consumption"]) / pstdev(y),
                investment_rel_vol=pstdev(g["capital_formation"]) / pstdev(y),
                corr_y_c=_corr(y, g["consumption"]), corr_y_i=_corr(y, g["capital_formation"]))


def moment_comparison(periods: list[dict]) -> dict:
    model, train, holdout = model_moments(periods), data_moments("train"), data_moments("holdout")
    out = {}
    for k, (lo, hi) in MOMENT_BANDS.items():
        v = model[k]
        out[k] = dict(model=v, data_train=train[k], data_holdout=holdout[k], band=[lo, hi],
                      status="undefined" if v is None else ("inside" if lo <= v <= hi else "outside"))
    return out
