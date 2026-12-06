from tools.qualification.scale_matrix import cases,configuration,run_case
from civitas.normalization import audit_initial_endowments

def test_matrix_contract_and_normalization():
    matrix=cases()
    assert len({c["id"] for c in matrix})==19
    a=configuration(next(c for c in matrix if c["id"]=="normalized-1000-24"))
    b=configuration(next(c for c in matrix if c["id"]=="normalized-10000-24"))
    c=configuration(next(c for c in matrix if c["id"]=="population_only-10000-24"))
    x,y,z=map(audit_initial_endowments,(a,b,c))
    assert x.firms_per_person==y.firms_per_person!=z.firms_per_person
    assert x.initial_resource_per_person==y.initial_resource_per_person!=z.initial_resource_per_person

def test_scale_restart_full_state(tmp_path):
    cell=dict(id="restart-small",mode="normalized",n=1000,steps=4)
    result=run_case(cell,tmp_path)
    assert result["status"]=="verified" and result["restart_periods"]==2
    assert result["peak_rss_bytes"]>0 and result["discrepancies"]==0
