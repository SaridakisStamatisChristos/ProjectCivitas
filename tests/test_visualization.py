import json
from dataclasses import replace
from pathlib import Path

import pytest

from civitas import sdk, visualization as viz
from civitas.cli import main
from civitas.model import Scenario

def test_real_run_figures_and_exports(tmp_path):
    pytest.importorskip("matplotlib")
    c=Scenario(name="plot",population=20,steps=2,labor_participation=0)
    root=tmp_path/"run"
    sdk.run(c,root)
    report=viz.from_runs([root],"unemployment_rate")
    assert all(p["mean"] is None and p["missing"]==1 for p in report["series"][0]["points"])
    assert viz.render(report,tmp_path/"undefined.svg").read_text(encoding="utf-8").find("No defined observations")>=0 or (tmp_path/"undefined.svg").stat().st_size>1000
    production=viz.from_runs([root],"production_units")
    assert production["series"][0]["points"][0]["mean"]==0
    assert viz.render(production,tmp_path/"production.png").read_bytes()[:8]==b"\x89PNG\r\n\x1a\n"
    assert json.loads(viz.export_data(production,tmp_path/"plot.json").read_text(encoding="utf-8"))==production
    assert "model output" in viz.export_data(production,tmp_path/"plot.csv").read_text(encoding="utf-8")
    assert main(["plot","--run",str(root),"--metric","production_units","--output",str(tmp_path/"cli.svg")])==0

def test_suite_uncertainty_uses_observed_seeds(tmp_path):
    c=Scenario(name="plot-suite",population=20,steps=2)
    root=tmp_path/"suite"
    sdk.run_suite(root,{"schema_version":1,"base":c.to_dict(),"seeds":[1,2],"factors":{"tax_rate":[0,.2]}})
    report=viz.from_suite(root,"production_units")
    assert len(report["series"])==2
    for s in report["series"]:
        assert len(s["points"])==2
        for p in s["points"]:
            assert p["n"]==2 and p["missing"]==0
            assert p["mc95_low"]<=p["mean"]<=p["mc95_high"]
    assert "not empirical" in report["limitation"]

def test_units_and_missing_are_explicit():
    c=Scenario(name="units",population=20)
    assert "bundle" in viz.metric_unit(c,"production_units")
    assert viz._point(1,[0,None])["mean"]==0
    assert viz._point(1,[0,None])["missing"]==1
    assert viz._point(1,[None])["mean"] is None
    with pytest.raises(ValueError):
        viz.metric_unit(c,"arbitrary")
    with pytest.raises(ValueError):
        viz.metric_unit(c,"production_by_sector")

def test_typed_flow_and_mixed_unit_rejection(tmp_path):
    from copy import deepcopy
    c=Scenario.from_file(Path(__file__).resolve().parents[1]/"scenarios/production_network.json")
    raw=deepcopy(c.commodity_catalog)
    raw["units"].append(dict(id="kg",dimension="mass",numerator=1,denominator=1))
    next(x for x in raw["commodities"] if x["id"]=="raw")["unit"]="kg"
    c=replace(c,commodity_catalog=raw,steps=1)
    c.validate()
    root=tmp_path/"typed"
    sdk.run(c,root)
    for metric in ("production_units","consumption_units","quoted_price_mean_cents"):
        with pytest.raises(ValueError,match="mixed commodity units"):
            viz.from_runs([root],metric)
    report=viz.from_runs([root],"intermediate_inputs_used:raw")
    assert "kg" in report["unit"]
    expected=sdk.inspect_run(root)["observations"][0]["intermediate_inputs_used"]["raw"]
    assert report["series"][0]["points"][0]["mean"]==expected

def test_observed_balance_sheet_matches_actual_final_checkpoint(tmp_path):
    from civitas.balance_sheet import capture_book_snapshot
    from civitas.persistence import checkpoint_load
    c=Scenario(name="book",population=20,steps=1,cost_basis_accounting_enabled=True)
    root=tmp_path/"book"
    sdk.run(c,root)
    cfg,state,_=checkpoint_load(root/"checkpoint.npz")
    expected=capture_book_snapshot(state,cfg).totals()["firm_total_book_equity_cents"]
    report=viz.from_runs([root],"book_firm_total_book_equity_cents")
    assert report["series"][0]["points"][0]["mean"]==expected
