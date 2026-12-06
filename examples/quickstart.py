"""Executable installed-package example; outputs must be new or empty."""
from pathlib import Path
import argparse
from civitas import sdk

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    root = parser.parse_args().output
    if root.exists() and any(root.iterdir()):
        raise ValueError("use a new or empty example directory")
    root.mkdir(parents=True, exist_ok=True)
    scenario = Path(__file__).resolve().parents[1] / "scenarios" / "market.json"
    sdk.run(scenario, root / "run", steps=4, audit_ledger=True)
    result = sdk.audit_run(root / "run")
    assert result["exact_replay"] and result["periods"] == 4
    sdk.resume(root / "run" / "checkpoint.npz", root / "continued", steps=2)
    assert sdk.audit_run(root / "continued")["exact_replay"]
    sdk.export_run(root / "run", root / "observations.csv")
    print(result)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
