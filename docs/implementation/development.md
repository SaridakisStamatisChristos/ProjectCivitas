# Development and execution contracts (Campaign A)

The existing engine is a synchronous, discrete-period local CPU model. Money is
integer cents, physical quantities use integer units, rates are model parameters
and periods are abstract rather than calibrated months. Simulation.run and step
operate on the authoritative State. A rejected step rolls back state and RNG.
The direct module-level transition helpers operate inside that transaction;
they are not an independent transactional SDK.

## Order and ownership

Optional owner-funded re-entry and servicing existing loans occur before new
production. Capital depreciates, resources regenerate, firms hire and pay
wages, allocate extraction, and produce. Wage taxes/redistribution and
household purchases precede optional capital investment and financing.
Dividends and savings precede insolvency closure; period-end accounting,
posted-price updates and trace auditing reconcile state. The economic kernel
does not create money; household savings and bilateral loans are existing cash
and matched noncash claims. Fixed-slot lifecycle and one-product-per-sector
semantics are unchanged. Future campaigns require opt-in versioned contracts.

State stores signed int64 stocks and cents; intermediates use checked storage
or Python integer arithmetic. Ordinary-scale historical rounding is retained;
large monetary values use exact decimal-rate arithmetic past 2^53-1.
Allocation limits (512 MiB estimated dense state and 512 MiB checkpoint archive
expansion) are intentional fail-closed workstation boundaries, not claims
about peak process memory. Formats 1–6 remain supported through explicit
validation; saves use same-directory atomic replacement. No pickle loading.
The seed drives PCG64, with named independent seed derivations for regional
assignment and world-generation/ownership effects. Legacy RNG ordering is
preserved by parity checks.

## Clean development installation

Use native CPython 3.11 or newer. Runtime dependencies are NumPy only;
installation initially needs a local wheel cache or package access. Once
installed, execution is offline; no service, GPU, database or API is required.

```sh
python -m venv .venv
# Ubuntu: source .venv/bin/activate
# Windows PowerShell: .venv\Scripts\Activate.ps1
python -m pip install -e '.[test]'
python -m pytest -q
civitas run --scenario scenarios/market.json --steps 2 --output results/fresh
civitas resume --checkpoint results/fresh/checkpoint.npz --steps 2 --output results/resumed
```

For offline installation prepare compatible wheels on the target platform:
`python -m pip wheel . -w wheelhouse` then
`python -m pip install --no-index --find-links wheelhouse civitas` (use the
distribution name from pyproject.toml if different). Keep the original result
directory and immutable scenario JSON for exact replay.

## Evidence gates

- Scoped source CI: Ubuntu 3.11, full regression while changing the core,
  exact projection of legacy metric trajectories and real legacy checkpoint
  migration, CLI run/resume.
- Portable baseline: native Ubuntu and Windows 3.11, clean package install,
  selected numerical/checkpoint tests and CLI run/resume; triggered on portable
  workflow changes and manually when dispatch is available.
- Research baseline: restore checksum-protected shards, re-execute three
  matched lifecycle seeds, record differences and independent accounting
  audits, isolate CPU/memory benchmark workloads. Linux reference measurements
  are not throughput guarantees.
- Release gate: separate Windows/Ubuntu Python 3.11–3.14 wheel/source build,
  full tests, parity and CLI checks; review PR opening or explicit manual run.
  A workflow definition is not qualification evidence; require actual results
  and exact source SHA. The full scientific F/J gates must be added before
  those release candidates.

Outputs and archives are never regenerated over historical evidence. See
requirements.md and CHECKPOINT.md for actual evidence and open requirements.
