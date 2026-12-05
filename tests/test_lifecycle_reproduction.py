from research.run_firm_lifecycle import seed_run

def test_published_experiment_control_arm_uses_legacy_schema():
    result = seed_run(1)
    control, treatment = result["arms"]
    assert len(control["per_period"]) == len(treatment["per_period"]) == 24
    assert control["liquidations"] == control["reentries"] == 0
    assert control["last_active_firms"] == 2
    assert treatment["liquidations"] >= 1
    assert all(r["money_discrepancy_cents"] == r["goods_discrepancy_units"] == 0 for arm in result["arms"] for r in arm["per_period"])
