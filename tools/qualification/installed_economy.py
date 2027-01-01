"""Run the closed economy from the installed package, not from the source tree, including save, resume and audit."""
import argparse
import json
from pathlib import Path

import civitas
from civitas.engine import Simulation
from civitas.euro_area_genesis import scenario
from civitas.persistence import checkpoint_load, checkpoint_save

p = argparse.ArgumentParser()
p.add_argument("--output", type=Path, required=True)
out = p.parse_args().output
source = Path(__file__).resolve().parents[2] / "src"
if source in Path(civitas.__file__).resolve().parents:
    raise SystemExit("civitas was imported from the source tree; install the package first")
c = scenario(seed=1, households=120, firms_per_sector=4, steps=8, closure=True)
whole, first = Simulation(c), Simulation(c)
expected = [r.metrics for r in whole.run(8)]
found = [r.metrics for r in first.run(4)]
out.mkdir(parents=True, exist_ok=True)
checkpoint_save(out / "saved.npz", c, first.state, first.rng.bit_generator.state)
again, state, rng = checkpoint_load(out / "saved.npz")
found += [r.metrics for r in Simulation(again, state=state, rng_state=rng).run(4)]
if found != expected:
    raise SystemExit("the resumed run differs")
result = dict(status="PASS", version=civitas.__version__, periods=8, split=[4, 4])
(out / "result.json").write_text(json.dumps(result) + "\n", encoding="utf-8")
print(result)
