"""Render R4-R6 evidence JSON into Markdown tables (no numbers typed by hand)."""
import argparse
import json
from pathlib import Path
from statistics import median


def fmt(v, digits=3):
    if v is None:
        return "—"
    if isinstance(v, float):
        return f"{v:.{digits}f}"
    return str(v)


def calibration(d):
    out = [f"Calibration version {d.get('calibration_version', 1)}: {len(d['ranking'])} candidates, train seeds "
           f"{d['train_seeds']}, holdout seeds {d['holdout_seeds']}, {d['households']} households, {d['steps']} quarters, "
           f"warmup {d['warmup']}.", "",
           f"Best train loss {fmt(d['best_train_mean_loss'], 1)}; same parameters on holdout seeds "
           f"{fmt(d['best_holdout_mean_loss'], 1)}; default parameters on holdout seeds {fmt(d['default_holdout_mean_loss'], 1)}.", "",
           "| Free parameter | Default | Bounds | Calibrated |", "|---|---|---|---|"]
    for k, v in d["free_parameters"].items():
        out.append(f"| {k} | {v['default']} | {v['low']}–{v['high']} | {d['best'][k]} |")
    rows = d["holdout"]
    names = list(rows[0]["moments"])
    out += ["", "| Quantity (holdout median) | Model |", "|---|---|"]
    for n in names:
        vals = [r["moments"][n] for r in rows if r["moments"][n] is not None]
        out.append(f"| {n} | {fmt(median(vals)) if vals else '—'} |")
    inside = [r["counts"]["inside"] for r in rows]
    out += ["", f"Targets inside their band on holdout seeds: {inside} of {sum(rows[0]['counts'].values())}."]
    return "\n".join(out)


def stylized(d):
    facts = None
    out = [f"{d['households']} households, {d['firms_per_sector']} firms per sector, {d['steps']} quarters, "
           f"warmup {d['warmup']}.", ""]
    for key, run in d["runs"].items():
        if "error" in run:
            out.append(f"- {key}: error {run['error']}")
            continue
        facts = facts or list(run["facts"])
    out += ["| Run | " + " | ".join(facts) + " | firm-size skew | exits | Gini start→end | mean unemployment |",
            "|---|" + "---|" * (len(facts) + 4)]
    for key, run in d["runs"].items():
        if "error" in run:
            continue
        cells = [f"{run['facts'][f]['status']} ({fmt(run['facts'][f].get('value'), 2)})" for f in facts]
        u = run["unemployment_path"][d["warmup"]:]
        mi = run["micro"]
        out.append(f"| {key} | " + " | ".join(cells) +
                   f" | {fmt(mi['mean_firm_employment_skewness'], 2)} | {mi['firm_exits']} | "
                   f"{fmt(mi['wealth_gini_start'], 2)}→{fmt(mi['wealth_gini_end'], 2)} | {fmt(sum(u) / len(u))} |")
    return "\n".join(out)


def replays(d):
    out = [f"Shock at quarter {d['shock_quarter']}, seeds {d['seeds']}, {d['households']} households, {d['steps']} quarters. "
           "Paired differences versus the matched control (min / median / max across seeds).", "",
           "| Arm | Output after shock | Mean unemployment after | Cumulative balance after | Final debt | Final bank loans |",
           "|---|---|---|---|---|---|"]
    for arm, r in d["paired_delta_ranges"].items():
        def cell(k, digits=0):
            x = r[k]
            return f"{fmt(x['min'], digits)} / {fmt(x['median'], digits)} / {fmt(x['max'], digits)}"
        out.append(f"| {arm} | {cell('output_after_shock')} | {cell('mean_unemployment_after', 4)} | "
                   f"{cell('cumulative_balance_after')} | {cell('final_debt')} | {cell('final_loans')} |")
    out += ["", "Not run: " + "; ".join(f"{k} ({v})" for k, v in d["not_run"].items())]
    return "\n".join(out)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--calibration", type=Path, required=True)
    p.add_argument("--stylized", type=Path, required=True)
    p.add_argument("--replays", type=Path, required=True)
    a = p.parse_args()
    print("### R4 calibration\n\n" + calibration(json.loads(a.calibration.read_text())))
    print("\n### R5 stylized facts\n\n" + stylized(json.loads(a.stylized.read_text())))
    print("\n### R6 policy replays\n\n" + replays(json.loads(a.replays.read_text())))
