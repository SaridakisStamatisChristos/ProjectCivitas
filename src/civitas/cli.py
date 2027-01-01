"""CLI for simulation execution, checkpoints, and replicated scenario experiments."""
from __future__ import annotations
import argparse
from dataclasses import replace
import json
from pathlib import Path
import statistics
from civitas.engine import Simulation
from civitas.model import Scenario
from civitas.persistence import checkpoint_load


def _run(sim: Simulation, steps: int, output: Path) -> dict:
    from civitas.sdk import execute
    return execute(sim, steps, output)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="civitas", description="Local-first artificial civilization laboratory")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="execute one scenario")
    run.add_argument("--scenario", required=True, type=Path)
    run.add_argument("--audit-ledger", action="store_true",
                     help="trace and independently verify every monetary/credit transaction")
    run.add_argument("--steps", type=int)
    run.add_argument("--seed", type=int)
    run.add_argument("--output", type=Path, default=Path("results/run"))
    resume = sub.add_parser("resume", help="continue an exact saved simulation state")
    resume.add_argument("--checkpoint", required=True, type=Path)
    resume.add_argument("--steps", type=int, required=True)
    resume.add_argument("--output", type=Path, default=Path("results/resumed"))
    suite = sub.add_parser("suite", help="replicated runs across scenario files")
    suite_input = suite.add_mutually_exclusive_group(required=True)
    suite_input.add_argument("--scenarios", nargs="+", type=Path)
    suite_input.add_argument("--plan", type=Path, help="source-bound resumable experiment plan")
    suite.add_argument("--max-new-cells", type=int, help="checkpoint after this many new plan cells")
    suite.add_argument("--seeds", default="7,11,13")
    suite.add_argument("--steps", type=int)
    suite.add_argument("--output", type=Path, default=Path("results/suite"))
    genesis = sub.add_parser("genesis", help="generate a reproducible initial world")
    genesis.add_argument("--plan", type=Path, help="optional JSON plan with parameter distributions")
    genesis.add_argument("--society", action="store_true", help="generate an integrated v2 society bundle")
    genesis.add_argument("--mode", choices=("configured", "randomized", "hybrid"), default="hybrid")
    genesis.add_argument("--seed", type=int, default=42)
    genesis.add_argument("--name", default="genesis_world")
    genesis.add_argument("--population", type=int, default=10000)
    genesis.add_argument("--output", required=True, type=Path)
    genesis.add_argument("--force", action="store_true", help="replace an existing generated world")
    verify = sub.add_parser("verify-world", help="verify genesis plan, scenario, checkpoint and hashes")
    verify.add_argument("--world", required=True, type=Path)
    balance = sub.add_parser("balance-sheet", help="reconstruct book-value statements from a saved checkpoint")
    balance.add_argument("--checkpoint", required=True, type=Path)
    balance.add_argument("--details", action="store_true", help="include every household and firm account")
    balance.add_argument("--output", type=Path, help="write JSON report instead of printing")
    validate = sub.add_parser("validate", help="validate an editable scenario")
    validate.add_argument("--scenario", required=True, type=Path)
    verification = sub.add_parser("verify", help="verify a source-bound suite")
    verification.add_argument("--suite", required=True, type=Path)
    verification.add_argument("--historical", action="store_true", help="inspect compatible historical records without requiring current source")
    for command in ("inspect", "audit", "export"):
        action = sub.add_parser(command, help=f"{command} a recorded run")
        action.add_argument("--run", required=True, type=Path)
        if command == "export":
            action.add_argument("--output", required=True, type=Path)
    compare = sub.add_parser("compare", help="compare two runs by matching period")
    compare.add_argument("--left", required=True, type=Path)
    compare.add_argument("--right", required=True, type=Path)
    compare.add_argument("--metric", required=True)
    plot = sub.add_parser("plot", help="render actual run or experiment observations")
    source = plot.add_mutually_exclusive_group(required=True)
    source.add_argument("--run", nargs="+", type=Path)
    source.add_argument("--suite", type=Path)
    plot.add_argument("--metric", required=True)
    plot.add_argument("--output", required=True, type=Path)
    plot.add_argument("--data", type=Path)
    plot.add_argument("--historical", action="store_true")
    observatory = sub.add_parser("observatory", help="compare verified society and integrated macroeconomic records")
    observatory.add_argument("--run", nargs="+", required=True, type=Path)
    observatory.add_argument("--output", required=True, type=Path)
    observatory.add_argument("--no-figures", action="store_true")
    workstation = sub.add_parser("workstation", help="start the offline local browser workstation")
    workstation.add_argument("--workspace", type=Path, default=Path("results/workstation"))
    workstation.add_argument("--port", type=int, default=0)
    workstation.add_argument("--no-browser", action="store_true")
    args = parser.parse_args(argv)
    from civitas import sdk
    from civitas.experiments import read_json
    if args.command == "workstation":
        from civitas.workstation import serve
        serve(args.workspace,args.port,open_browser=not args.no_browser)
        return 0
    elif args.command == "observatory":
        result=sdk.observatory(args.run,args.output,figures=not args.no_figures)
    elif args.command == "plot":
        from civitas import visualization as viz
        report = (viz.from_runs(args.run, args.metric) if args.run is not None else
                  viz.from_suite(args.suite, args.metric, historical=args.historical))
        path = viz.render(report, args.output)
        if args.data is not None:
            viz.export_data(report, args.data)
        result = {"output": str(path), "unit": report["unit"], "limitation": report["limitation"]}
    elif args.command == "validate":
        result = sdk.validate_scenario(args.scenario).to_dict()
    elif args.command == "verify":
        result = sdk.verify_suite(args.suite, require_current=not args.historical)
    elif args.command == "inspect":
        result = sdk.inspect_run(args.run)
    elif args.command == "audit":
        result = sdk.audit_run(args.run)
    elif args.command == "export":
        result = {"output": str(sdk.export_run(args.run, args.output))}
    elif args.command == "compare":
        result = sdk.compare_runs(args.left, args.right, args.metric)
    elif args.command == "suite" and args.plan is not None:
        if args.steps is not None or args.seeds != "7,11,13":
            parser.error("plan supplies steps and seeds")
        result = sdk.run_suite(args.output, read_json(args.plan), max_new_cells=args.max_new_cells)
    else:
        result = None
    if result is not None:
        print(json.dumps(result, indent=2, allow_nan=False))
        return 0
    if args.command == "balance-sheet":
        from civitas.balance_sheet import capture_book_snapshot
        scenario, state, _ = checkpoint_load(args.checkpoint)
        state.validate()
        report = capture_book_snapshot(state, scenario).as_dict(details=args.details)
        result = json.dumps(report, indent=2, allow_nan=False) + "\n"
        if args.output is None:
            print(result, end="")
        else:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(result, encoding="utf-8")
            print(str(args.output))
    elif args.command == "verify-world":
        from civitas.world_genesis import verify_world
        print(json.dumps(verify_world(args.world), indent=2))
    elif args.command == "genesis":
        from civitas.world_genesis import default_plan, write_world
        from civitas.society_genesis import default_society_plan
        factory=default_society_plan if args.society else default_plan
        plan = (json.loads(args.plan.read_text(encoding="utf-8")) if args.plan is not None else
                factory(mode=args.mode, seed=args.seed, name=args.name, population=args.population))
        print(json.dumps(write_world(args.output, plan, force=args.force), indent=2))
    elif args.command == "run":
        c = Scenario.from_file(args.scenario)
        override = {"seed": args.seed} if args.seed is not None else {}
        if args.audit_ledger:
            override["transaction_trace"] = True
        if override:
            c = replace(c, **override)
        c.validate()
        result = _run(Simulation(c), c.steps if args.steps is None else args.steps, args.output)
        print(json.dumps(result, indent=2))
    elif args.command == "resume":
        c, state, rng = checkpoint_load(args.checkpoint)
        result = _run(Simulation(c, state=state, rng_state=rng), args.steps, args.output)
        print(json.dumps(result, indent=2))
    else:
        seeds = [int(s) for s in args.seeds.split(",")]
        if not seeds or any(seed < 0 for seed in seeds):
            parser.error("seeds must be nonnegative integers")
        if args.max_new_cells is not None:
            parser.error("--max-new-cells requires --plan")
        if len(set(seeds)) != len(seeds):
            parser.error("duplicate seeds")
        scenarios = [sdk.validate_scenario(p) for p in args.scenarios]
        names = [c.name for c in scenarios]
        if len(set(names)) != len(names) or any(
                not n or n in (".", "..") or "/" in n or chr(92) in n or ":" in n
                for n in names):
            parser.error("scenario names must be distinct safe directory names")
        args.output.mkdir(parents=True, exist_ok=True)
        grouped: dict[str, list[dict]] = {}
        for scenario in scenarios:
            for seed in seeds:
                c = replace(scenario, seed=seed)
                c.validate()
                run_meta = _run(Simulation(c), c.steps if args.steps is None else args.steps,
                                args.output / c.name / f"seed_{seed}")
                if run_meta["last_metrics"] is not None:
                    grouped.setdefault(c.name, []).append(run_meta["last_metrics"])
        summary = {}
        for name, observations in grouped.items():
            summary[name] = {"replications": len(observations)}
            for metric in ("employment_rate", "consumption_units", "production_units",
                           "income_gini", "disposable_income_gini",
                           "modeled_net_worth_gini", "liquid_wealth_gini", "resource_stock",
                           "capital_stock_units", "capital_added_units",
                           "capital_depreciated_units", "capital_interfirm_purchases_cents",
                           "disposable_income_total_cents",
                           "household_savings_stock_cents", "household_savings_deposited_cents",
                           "household_savings_withdrawn_cents", "household_monetary_assets_gini",
                           "firm_profit_proxy_cents", "firm_capital_depreciation_expense_cents",
                           "firm_cashflow_discrepancy_cents", "household_cashflow_discrepancy_cents",
                           "money_discrepancy_cents",
                           "goods_discrepancy_units", "capital_discrepancy_units"):
                vals = [r[metric] for r in observations if r[metric] is not None]
                summary[name][metric] = {
                    "mean": statistics.mean(vals) if vals else None,
                    "sample_sd": statistics.stdev(vals) if len(vals) > 1 else None,
                    "n": len(vals),
                }
        (args.output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
