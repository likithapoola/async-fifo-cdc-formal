# Asynchronous FIFO with CDC and formal verification

A synthesizable SystemVerilog FIFO that passes data between two unrelated clocks, with a self-checking simulation regression and unbounded formal proofs.

![Flag latency across the clock crossing](docs/img/flag_latency.png)

## Results

| Evidence | Result |
|---|---|
| Simulation | 275 tests, 0 failures: depths 4, 8, 16 × widths 1, 16 |
| Random seeds | 10 at the default size, 5 at each other size |
| Formal, unbounded | All 20 properties, including data order, at depth × width 4×1, 4×2, 8×2, **8×16 (default)** and 16×1 |
| Formal, bounded | The same 20 properties to 40 steps at 4×2 and 8×1, without helper invariants |
| Covers | All 14 reached at depths 4 and 8 |
| Injected defects | 3 of 3 caught by both formal and simulation |
| Vivado timing and CDC | **Not run** (Vivado not available) |

Details: [simulation results](docs/evidence/simulation.md) · [formal status per property](docs/evidence/formal.md)

## Documents

- [Specification](docs/SPEC.md): interface, reset contract, how it works, physical requirements
- [Verification matrix](docs/VERIFICATION.md): what is checked where, the clock model, and the limits
- [Interview walkthrough](docs/INTERVIEW.md): five-minute script, demo and counterexample

## Layout

```
rtl/          async_fifo.sv (top), gray_sync.sv, reset_sync.sv, fifo_mem.sv
tests/        cocotb bench, tests, demo and runner
formal/       capability probe, FIFO harness, SBY jobs, defect patches
constraints/  example XDC (never run)
scripts/      defect runner, waveform figures, result tables
docs/         documents, figures and recorded evidence
```

## Setup

Needs Verilator, Python 3.12, and the OSS CAD Suite (Yosys, SymbiYosys and solvers). Everything except Verilator installs inside the project, in `.tools/`:

```sh
brew install verilator python@3.12
python3.12 -m venv .tools/py
.tools/py/bin/pip install cocotb==2.1.0 matplotlib==3.11.2
curl -L https://github.com/YosysHQ/oss-cad-suite-build/releases/download/2026-12-29/oss-cad-suite-darwin-arm64-20261229.tgz | tar xz -C .tools
```

For another platform, pick the matching archive from the same release. To use tools already on your `PATH`, run `make PY=python3 OSS= <target>`.

Recorded versions (`make versions`):

| Tool | Version |
|---|---|
| Verilator | 5.054 |
| Python / cocotb | 3.12.10 / 2.1.0 |
| Yosys | 0.72+148 (ad144c706) |
| SymbiYosys | 0.72 |
| Yices / Bitwuzla | 2.8.0 / 0.9.1 |
| Platform | macOS 27.0.1, Apple silicon |

## Commands

| Command | What it does |
|---|---|
| `make quick` | Lint, parameter check, smoke test, probe, one proof, one cover |
| `make lint` / `make config-check` | Verilator `-Wall` / bad parameters are rejected |
| `make smoke` | Two-clock smoke test |
| `make directed` | Directed tests, default size |
| `make seeds SEEDS=1,2,3` | Random tests with chosen seeds; prints accepted counts |
| `make sim` | Full simulation matrix |
| `make demo` | Interview demo with waveform |
| `make probe` | Minimal multiclock formal job |
| `make prove` / `make pdr` | Unbounded proofs, with / without helper invariants |
| `make bmc` | Bounded checks to step 40 |
| `make cover` | Reachability of real traffic |
| `make mutants` | Injected defects must fail, then the clean design must pass |
| `make synth` | Yosys mapping to Xilinx 7-series cells |
| `make figures report` | Regenerate figures and result tables |
| `make all` | The full flow, about 9 minutes on an Apple silicon laptop |

`directed` and `seeds` accept `CONFIG=4x1` (depth × width). In `make probe`, the `bug` task and in `make mutants`, every mutant are *expected* to report `FAIL`.

## Scope of the proofs

The proofs cover the RTL for every ordering of clock edges, any number of resets, and any input traffic, at the listed sizes. They treat flip-flops as ideal. They say nothing about metastability, wire delay or skew between Gray bits.

Those depend on implementation: `ASYNC_REG` placement, a bus-skew limit on each Gray pointer, and bounded delay from storage to `rd_data`. The [example XDC](constraints/async_fifo_example.xdc) shows how to express them.

**Still to do with Vivado:** apply the XDC to a real target, then review `report_cdc -details`, `report_bus_skew`, `report_timing_summary` and `report_exceptions -ignored`.
