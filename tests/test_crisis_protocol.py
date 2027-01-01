from dataclasses import replace
import pytest
from civitas.engine import Simulation
from civitas.model import Scenario
from civitas.numeric import I64_MAX
from civitas.crisis_protocol import audit


def config():
    return Scenario.from_file('scenarios/integrated_two_bank_cross_credit_v1.json')


def test_dated_supply_cap_preserves_prior_transactions_and_allows_collapse():
    old=config();control=Simulation(old)
    c=replace(old,crisis_protocol=dict(schema_version=1,supply_caps=[dict(step=2,sector=k,max_units_per_firm=0) for k in range(len(old.sectors))]))
    s=Simulation(c)
    for i in range(8):
        a,b=s.step(),control.step()
        if i<2:
            assert {k:v for k,v in a.metrics.items() if k!='crisis_protocol'}==b.metrics
            assert a.monetary_transactions==b.monetary_transactions and a.physical_transactions==b.physical_transactions
        else:
            assert a.metrics['production_units']==a.metrics['employed']==0
            assert a.metrics['crisis_protocol']['supply_caps']==[0]*len(c.sectors)
        assert a.metrics['money_discrepancy_cents']==a.metrics['goods_discrepancy_units']==a.metrics['resource_discrepancy_units']==0
    a.metrics['crisis_protocol']['supply_caps'][0]=I64_MAX
    with pytest.raises(AssertionError):audit(c,7,a)


def test_shock_schema_rejects_duplicate_and_invalid_caps():
    old=config();row=dict(step=2,sector=0,max_units_per_firm=0)
    for caps in ([row,row],[{**row,'step':True}],[{**row,'sector':99}],[{**row,'max_units_per_firm':-1}]):
        with pytest.raises(ValueError):replace(old,crisis_protocol=dict(schema_version=1,supply_caps=caps)).validate()
    assert 'crisis_protocol' not in old.to_dict()
