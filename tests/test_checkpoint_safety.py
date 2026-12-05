"""Checkpoint trust-boundary and atomic replacement tests."""
from dataclasses import replace
import io
import json
import zipfile

import numpy as np
import pytest

from civitas.engine import Simulation
from civitas.model import Scenario
from civitas.persistence import checkpoint_load, checkpoint_save


@pytest.fixture
def saved(tmp_path):
    sim = Simulation(Scenario(name="checkpoint", population=16))
    sim.run(2)
    path = tmp_path / "checkpoint.npz"
    checkpoint_save(path, sim.scenario, sim.state, sim.rng.bit_generator.state)
    return path, sim


def corrupt(saved, tmp_path, key, value):
    path, _ = saved
    with np.load(path, allow_pickle=False) as archive:
        fields = {name: archive[name] for name in archive.files}
    fields[key] = value
    bad = tmp_path / "bad.npz"
    np.savez_compressed(bad, **fields)
    return bad


@pytest.mark.parametrize("key,value", [
    ("step", np.array(1.5)),
    ("household_of_agent", np.full(16, 999, dtype=np.int64)),
    ("last_employment", np.full(16, 999, dtype=np.int32)),
    ("owner_offsets", np.array([0, 3], dtype=np.int64)),
    ("skills", np.full((16, 3), np.nan)),
    ("inventory", np.zeros((6, 1), dtype=np.int64)),
    ("firm_cash", np.zeros(6, dtype=np.float64)),
    ("rng_json", np.array('{"bit_generator":"MT19937"}')),
])
def test_malformed_state_rejected(saved, tmp_path, key, value):
    bad = corrupt(saved, tmp_path, key, value)
    with pytest.raises((ValueError, AssertionError)):
        checkpoint_load(bad)


def test_fake_npy_size_rejected_before_allocation(tmp_path):
    out = io.BytesIO()
    np.lib.format.write_array_header_1_0(out, {
        "descr": "<i8", "fortran_order": False, "shape": (10**12,)
    })
    path = tmp_path / "malicious.npz"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("household_cash.npy", out.getvalue())
    with pytest.raises(ValueError, match="shape/length"):
        checkpoint_load(path)


def test_duplicate_member_rejected(saved, tmp_path):
    path, _ = saved
    dest = tmp_path / "duplicate.npz"
    with zipfile.ZipFile(path) as old, zipfile.ZipFile(dest, "w") as new:
        for name in old.namelist():
            new.writestr(name, old.read(name))
        with pytest.warns(UserWarning):
            new.writestr("step.npy", old.read("step.npy"))
    with pytest.raises(ValueError, match="duplicate checkpoint"):
        checkpoint_load(dest)


def test_failed_save_preserves_previous_checkpoint(saved, monkeypatch):
    path, sim = saved
    before = path.read_bytes()
    def fail(path, *args):
        path.write_bytes(b"partial")
        raise OSError("injected write failure")
    monkeypatch.setattr("civitas.persistence._write_checkpoint", fail)
    with pytest.raises(OSError, match="injected"):
        checkpoint_save(path, sim.scenario, sim.state, sim.rng.bit_generator.state)
    assert path.read_bytes() == before
    assert list(path.parent.iterdir()) == [path]


def test_simulation_rejects_bad_identity_before_indexing():
    sim = Simulation(Scenario(name="identity", population=8))
    sim.state.household_of_agent[0] = -1
    with pytest.raises(ValueError, match="household ID"):
        Simulation(sim.scenario, state=sim.state)


def test_huge_dense_state_rejected_without_allocation():
    with pytest.raises(ValueError, match="dense state"):
        Scenario(name="too-big", population=100_000_000, initial_household_cash_cents=0).validate()
