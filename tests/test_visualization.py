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
    assert viz.render(report,tmp_path/"undefined.svg").read_text().find("No defined observations")>=0 or (tmp_path/"undefined.svg").stat().st_size>1000
    production=viz.from_runs([root],"production_units")
    assert production["series"][0]["points"][0]["mean"]==0
    assert viz.render(production,tmp_path/"production.png").read_bytes()[:8]==b"\x89PNG\r\n\x1a\n"
    assert json.loads(viz.export_data(production,tmp_path/"plot.json").read_text())==production
    assert "model output" in viz.export_data(production,tmp_path/"plot.csv").read_text()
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
