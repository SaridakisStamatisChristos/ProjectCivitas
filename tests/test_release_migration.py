"""Which versions' saved runs this release opens."""
import numpy as np
import pytest

from civitas.engine import Simulation
from civitas.euro_area_genesis import scenario
from civitas.model import Scenario
from civitas.persistence import checkpoint_load, checkpoint_save


def relabelled(tmp_path, c, version):
    sim = Simulation(c)
    sim.run(1)
    path = tmp_path / "saved.npz"
    checkpoint_save(path, c, sim.state, sim.rng.bit_generator.state)
    with np.load(path, allow_pickle=False) as z:
        fields = {k: z[k] for k in z.files}
    np.savez_compressed(path, **dict(fields, software_version=np.array(version)))
    return path


def test_runs_saved_by_the_previous_release_open(tmp_path):
    assert checkpoint_load(relabelled(tmp_path, Scenario(name="saved", population=20), "0.3.0rc1"))[1].step == 1


@pytest.mark.parametrize("version", ["0.3.0", "0.4.0", "0.5.0rc1"])
def test_unknown_versions_are_refused(tmp_path, version):
    with pytest.raises(ValueError, match="software version"):
        checkpoint_load(relabelled(tmp_path, Scenario(name="saved", population=20), version))


def test_unreleased_deposit_economy_saves_are_refused(tmp_path):
    c = scenario(seed=7, households=120, firms_per_sector=4, steps=2, closure=True)
    with pytest.raises(ValueError, match="software version"):
        checkpoint_load(relabelled(tmp_path, c, "0.3.0rc1"))
