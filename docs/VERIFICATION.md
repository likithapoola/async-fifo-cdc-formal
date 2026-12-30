# Verification plan and matrix

Result tables are generated from run outputs: [simulation](evidence/simulation.md) and [formal](evidence/formal.md).

## Requirement matrix

Simulation tests are in `tests/test_async_fifo.py`. Their checks are in `tests/fifo_bench.py` and run on every clock edge of every test. Formal properties are in `formal/fv_async_fifo.sv`.

| Requirement | Simulation | Formal |
|---|---|---|
| Words come out once, in order | scoreboard, all tests | `a_data_order` |
| Never above capacity or below zero | scoreboard, all tests | `a_no_overflow`, `a_no_underflow`, `a_count_range` |
| `rd_valid` matches accepted reads | all tests | `a_data_order`, `a_valid_clear`, `a_valid_hold` |
| `rd_data` holds without a read | all tests | `a_data_hold` |
| Pointers equal accepted operations | all tests | `a_wptr_count`, `a_rptr_count` |
| Blocked requests change nothing | `overfill_and_empty_read` (pointer and storage) | `a_wr_inhibit`, `a_rd_inhibit` |
| One Gray bit per step at the source | all tests | `a_wgray_onebit`, `a_rgray_onebit` |
| Synchronized pointer may skip values, never overtakes | all tests; skips seen in `streaming` | `h_chain`; skips shown by `c_view_skips_*` |
| Flags never clear when they must be set | all tests | `a_full_safe`, `a_empty_safe` |
| Flags correct within three local edges | `flag_latency` (exactly 3) | `a_full_fresh`, `a_empty_fresh` |
| Reset clears everything without a clock | `reset_nonempty` (clocks running and stopped) | `a_reset_clears` |
| Active on the second local edge, either order | `release_order` | `a_wr_release`, `a_rd_release`, `c_wr_first`, `c_rd_first` |
| Old contents gone after reset | `reset_nonempty`: empty reads, then a fresh word unlike the stale one | `a_data_order` with free resets, `c_flush_restart` |
| Wraparound | `fill_drain_wrap` (3 pointer wraps) | unbounded proof, `c_wrap_both` |
| Coincident edges | `same_edge_accepts`, `equal_phase_0`, `ratio_2_to_1_aligned` | `c_same_edge` |
| Stopped clocks | `stopped_clocks`, `random_traffic` | clocks are free inputs |
| Bad parameters rejected | `make config-check` | – |

## Simulation method

- **Setup.** cocotb drives Verilator. Six builds: `DEPTH` 4, 8, 16 with `DATA_WIDTH` 1 and 16.
- **One time base.** A single coroutine drives both clocks, so order is deterministic. Coincident edges are written in the same time step.
- **Observation order.** Requests are taken from values sampled before the edge. The scoreboard pops the old entry first, then appends a simultaneous write. Outputs are compared after the edge.
- **Destination pointer check.** The synchronized view must move forward and stay at or behind the source. It is *not* required to change one bit at a time, because a fast source can advance several steps between captures.
- **Timeouts.** Every wait has an edge limit, and waiting with both clocks stopped is an error.
- **Uninitialized state** is randomized, so no test relies on storage starting at zero.
- **Seeds.** `random_traffic` randomizes periods, phases, request rates, clock pauses and resets. The same seed gives the same accepted counts.

## Formal model

**Timestep.** One `gclk` step. `wr_clk` and `rd_clk` are free inputs: in each step, either may rise, fall or hold.

| Aspect | Covered |
|---|---|
| Clock relationship | every ordering of edges, so any ratio, phase or drift |
| Pauses | either or both clocks, any length |
| Coincident edges | yes; each domain samples the other's old value |
| Reset | low in step 0, then completely free: any time, any length, any number of times |
| Requests and data | free in every step |
| `DEPTH` × `DATA_WIDTH` | proofs 4×2, 8×2, 8×16, 16×1 and (PDR) 4×1; bounded 4×2, 8×1 |

**The only assumption is that reset is low in step 0.** Nothing is assumed about the clocks, the inputs or any DUT output.

**Ghost queue.** The reference model is a shift register with a count. It has no pointers, wrap bit or Gray code, so it cannot share a pointer bug with the design. On a shared edge, the read is compared with the old queue before the write is added.

**Proof methods.**

| Tasks | Method | Meaning |
|---|---|---|
| `prove_*` | k-induction (k = 4, Yices) with helpers `h_*` | Unbounded. Helpers are asserted and proved together with the rest |
| `pdr_d4_w1` | ABC PDR, no helpers | Unbounded. Shows the result does not depend on the helpers |
| `bmc_*` | Bitwuzla to step 40, no helpers | Bounded only |
| `cover_*` | Yices | Shows real traffic is reachable |

**Status.** All 20 `a_*` properties, data order included, are proved unbounded in the five proof configurations. `DEPTH=8, DATA_WIDTH=1` is only bounded, to step 40. That reaches full and back to empty (step 35 in `cover_d8_w2`), but not a wrap of both pointers (step 43). Other parameter values have no formal result.

**Progress.** No liveness property is claimed. `a_full_fresh` and `a_empty_fresh` count local clock edges instead of time, so they need no clock-progress assumption. If a clock stops, that domain's flag simply waits. In the covers, the solver chooses clocks that move.

## Injected defects

`make mutants` applies one patch at a time to a copy of the RTL. It requires a specific assertion **and** the scoreboard to fail, then reruns the clean design.

| Intentionally injected defect | Assertion refuted | Scoreboard message |
|---|---|---|
| `m1` read pointer advances on an empty read | `a_rd_inhibit`, step 6 | `RPTR: 1 != accepted 0` |
| `m2` read returns the wrong entry | `a_data_order`, step 13 | `DATA: rd_data=... expected ...` |
| `m3` full compare inverts only the wrap bit | `a_full_safe`, step 12 | `FULL: clear while the FIFO is full` |

Traces are in `docs/evidence/counterexamples/`.

## What this does not show

- **Metastability** is not modeled. A single changing Gray bit resolving to old or new matches some edge ordering the proof already covers. Long resolution times and MTBF are outside it.
- **Skew between Gray bits** is not modeled. If skew exceeded a source period, the one-bit argument would fail in silicon while every result here still passed. Only implementation constraints cover that.
- **No timing, placement or CDC tool report exists.** `make synth` runs Yosys for Xilinx 7-series and confirms that the design maps to LUT RAM and flip-flops with no structural errors. It is not a timing result.
- **One simulator.** Verilator is two-state, so X-propagation is not checked.
