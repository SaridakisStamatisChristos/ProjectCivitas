from pathlib import Path

import pytest

from civitas.experiments import read_json
from research.run_c1_capital_reference import ARM, JOBS, verify_prefix
from research.run_e8c_capital_maintenance import build


def test_predeclared_design():
    assert JOBS == {42:3000,101:3000,102:3000,301:1000,302:1000,303:1000}
    assert sum(JOBS.values()) == 12000


@pytest.mark.parametrize("seed", [42,101,102])
def test_original_build_fingerprint(seed):
    a, af = build(seed, ARM)
    b, bf = build(seed, ARM, allow_new_seed=True)
    old = next(x for x in read_json(Path(f"docs/implementation/e8c-evidence/seed-{seed}.json"))
               if x["arm"] == ARM)
    assert af == bf == old["opening_sha256"]
    assert a.scenario.to_dict() == b.scenario.to_dict()
    assert a.rng.bit_generator.state == b.rng.bit_generator.state
    assert a.step().metrics == b.step().metrics


@pytest.mark.parametrize("seed", [301,302,303])
def test_fresh_build_is_explicit(seed):
    with pytest.raises(ValueError):
        build(seed, ARM)
    a, af = build(seed, ARM, allow_new_seed=True)
    b, bf = build(seed, ARM, allow_new_seed=True)
    assert af == bf
    assert a.scenario.seed == seed
    assert a.scenario.steps == 1000
    assert a.step().metrics == b.step().metrics


def test_prefix_rejects_missing_or_changed_field():
    verify_prefix({"rng":"x","capital":100},{"rng":"x","capital":100})
    with pytest.raises(AssertionError):
        verify_prefix({"rng":"x"},{"rng":"x","capital":100})
    with pytest.raises(AssertionError):
        verify_prefix({"rng":"y","capital":100},{"rng":"x","capital":100})
