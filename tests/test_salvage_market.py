from copy import deepcopy
import pytest
from civitas.engine import Simulation
from civitas.physical_audit import capture_physical_opening,audit_physical_period,PhysicalAuditError
from test_firm_lifecycle import scenario,bankrupt

def salvage(**kwargs):
    return scenario(firm_identity_mode="legal_entity_v1",creditor_priority_rule="seniority_pro_rata_v1",
        firm_salvage_enabled=True,**kwargs)

def test_actual_sale_transfers_stock_basis_and_recovery():
    sim=Simulation(salvage())
    s=bankrupt(sim)
    before=s.total_money()
    p=sim.step()
    assert p.metrics["firm_salvage_inventory_units"]==3
    assert p.metrics["firm_salvage_capital_units"]==2
    assert p.metrics["firm_salvage_inventory_sales_cents"]==150
    assert p.metrics["firm_salvage_capital_sales_cents"]==100
    assert p.metrics["firm_salvage_basis_sold_cents"]==270
    assert p.metrics["firm_salvage_realized_gain_cents"]==-20
    assert p.metrics["loan_repayment_cents"]==250
    assert p.metrics["loan_defaults_cents"]==950
    assert p.metrics["firm_liquidation_inventory_units"]==p.metrics["firm_liquidation_capital_units"]==0
    assert s.inventory[1]==3 and s.firm_capital[1]==4
    assert s.firm_inventory_basis_cents[1]==150 and s.firm_capital_basis_cents[1]==300
    assert s.total_money()==before
    assert p.metrics["firm_book_equity_discrepancy_cents"]==0

def test_zero_bid_price_or_reserve_leaves_no_fictitious_recovery():
    for kwargs in ({"salvage_price_bps":0},{"salvage_buyer_cash_reserve_cents":100000}):
        sim=Simulation(salvage(**kwargs))
        bankrupt(sim)
        p=sim.step()
        assert p.metrics["firm_salvage_inventory_sales_cents"]==p.metrics["firm_salvage_capital_sales_cents"]==0
        assert p.metrics["loan_defaults_cents"]==1200
        assert p.metrics["firm_liquidation_inventory_units"]==3
        assert p.metrics["firm_liquidation_capital_units"]==2

def test_partial_sale_scraps_only_unsold_assets():
    sim=Simulation(salvage(salvage_max_units_per_buyer=1))
    s=bankrupt(sim)
    p=sim.step()
    assert p.metrics["firm_salvage_inventory_units"]==p.metrics["firm_salvage_capital_units"]==1
    assert p.metrics["firm_liquidation_inventory_units"]==2
    assert p.metrics["firm_liquidation_capital_units"]==1
    assert p.metrics["loan_repayment_cents"]==100
    assert p.metrics["loan_defaults_cents"]==1100
    assert p.metrics["goods_discrepancy_units"]==p.metrics["capital_discrepancy_units"]==0
    assert s.inventory[1]==1 and s.firm_capital[1]==3

def test_tampered_title_or_cash_link_fails_independent_replay():
    sim=Simulation(salvage())
    bankrupt(sim)
    opening=capture_physical_opening(sim.state)
    p=sim.step()
    for field in ("seller_basis_cents","cash_cents","units"):
        altered=deepcopy(p)
        event=next(e for e in altered.physical_transactions if e["kind"]=="salvage_inventory")
        event[field]+=1
        with pytest.raises(PhysicalAuditError):
            audit_physical_period(opening,sim.state,altered,sim.scenario)

def test_salvage_configuration_fails_closed():
    with pytest.raises(ValueError):
        Simulation(scenario(firm_salvage_enabled=True))
    with pytest.raises(ValueError):
        Simulation(salvage(salvage_price_bps=10001))
