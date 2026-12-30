# Hardware specification: `async_fifo`

A FIFO whose write side and read side run on unrelated clocks.

## Parameters

| Parameter | Default | Legal values |
|---|---|---|
| `DATA_WIDTH` | 16 | 1 or more |
| `DEPTH` | 8 | power of two, 4 or more |

Any other value stops elaboration with one of these messages:

```
async_fifo: DATA_WIDTH must be at least 1
async_fifo: DEPTH must be a power of two and at least 4
```

Verilator reports them as `USERERROR`, which is fatal by default. Do not build with `-Wno-fatal`, because that turns the check into a warning.

## Interface

| Port | Dir | Domain | Meaning |
|---|---|---|---|
| `rst_n` | in | async | Common reset, active low |
| `wr_clk` | in | write | Write clock |
| `wr_en` | in | write | Write request |
| `wr_data` | in | write | Data to store |
| `wr_full` | out | write | No write will be accepted |
| `wr_active` | out | write | Write domain is out of reset |
| `rd_clk` | in | read | Read clock |
| `rd_en` | in | read | Read request |
| `rd_data` | out | read | Registered read data |
| `rd_valid` | out | read | `rd_data` was updated by the last read edge |
| `rd_empty` | out | read | No read will be accepted |
| `rd_active` | out | read | Read domain is out of reset |

**Acceptance.** All signals are sampled just before the edge.

- A write is accepted on a rising `wr_clk` with `wr_active && wr_en && !wr_full`.
- A read is accepted on a rising `rd_clk` with `rd_active && rd_en && !rd_empty`.

**Read timing.** After an accepting edge, `rd_data` holds the oldest word and `rd_valid` is 1. Back-to-back reads keep `rd_valid` high. After any other read edge `rd_valid` is 0 and `rd_data` keeps its value.

**Blocked requests** change no pointer and no storage.

## Reset contract

1. `rst_n` low clears both domains at once, with or without clocks: pointers, `rd_data` and `rd_valid` go to 0, `wr_full` to 0, `rd_empty` to 1, and both `active` outputs to 0.
2. After `rst_n` rises, each domain becomes active on its own **second** rising clock edge. Either domain may be first.
3. An early writer may fill the FIFO before the reader is active. An early reader sees empty.
4. Reset flushes the FIFO. The storage array is **not** cleared; its old contents are unreachable because both pointers restart at 0 and `rd_empty` is 1.
5. `rst_n` must be glitch free and meet the technology's minimum pulse width. It may be released at any time relative to either clock.

Reset can change several Gray bits at once. That is safe because the same `rst_n` holds both pointer synchronizers in reset, so neither side can sample the change.

## How it works

```
 write domain                                        read domain
 wbin ─► wgray ───────────► [meta]─►[sync] ─► compare ─► rd_empty
   │                                                       │
   └─► storage (write port)      storage (read port) ─► rd_data
                                                           │
 wr_full ◄─ compare ◄─ [sync]◄─[meta] ◄─────────── rgray ◄─ rbin
```

**Wrap bit.** Pointers are `log2(DEPTH) + 1` bits. The low bits address storage. The extra bit records which lap the pointer is on, so equal pointers mean empty, and pointers exactly `DEPTH` apart mean full.

**Gray code.** Each pointer is also kept in a Gray-coded *register*, and only that register crosses. One bit changes per step, so a capture during a change gives either the old or the new pointer, never an unrelated one.

**Flags.** Both are registered and computed from the *next* local pointer:

- `rd_empty` when the next read Gray pointer equals the synchronized write pointer.
- `wr_full` when the next write Gray pointer equals the synchronized read pointer with its **top two bits inverted**. In Gray code, that is what "exactly `DEPTH` apart" looks like. At `DEPTH=4` the pointer is 3 bits, so two are inverted and one is compared directly.

**Flag latency.** A flag sets on the same edge as the local operation that causes it. It clears late: on exactly the third local edge after the remote operation in RTL simulation (first stage, second stage, flag register). In silicon, metastability can add one more edge. The delay is always in the safe direction.

**Throughput.** The full pointer round trip takes about six edges. With equal clocks, `DEPTH` 8 and 16 sustain one word per clock, while `DEPTH=4` manages roughly half (measured in [simulation results](evidence/simulation.md)).

## Entry ownership

The storage array has no synchronizer, yet its data crosses clock domains. It is safe because each entry has one owner at a time:

- **Writer to reader.** The word is stored on the same edge that advances `wgray`. The reader cannot select that entry until the new pointer has passed both synchronizer stages and cleared `rd_empty`. The earliest capturing edge is the fourth `rd_clk` edge after the write, so the word has been stable for about three read periods.
- **Reader to writer.** The word is copied into `rd_data` on the same edge that advances `rgray`. The writer cannot reuse the entry until that pointer has crossed back and cleared `wr_full`.

No entry is ever written while the reader may select it, so words cannot mix.

## Implementation notes

- **Storage** is a synchronous-write, combinational-read array followed by the `rd_data` register. This suits distributed (LUT) RAM. Block RAM would need changes, because its output register does not support the asynchronous clear used on `rd_data`.
- **Attributes.** `ASYNC_REG` is set on every synchronizer stage and `ram_style = "distributed"` on the array. Other tools ignore them.
- **`FORMAL` ports.** With `FORMAL` defined, extra outputs expose internal state to the proof harness. They are absent from normal builds.

## Physical requirements (not checked by simulation or formal)

RTL verification assumes that Gray bits arrive close together and that synchronizers resolve. The implementation must provide both:

| Path | Requirement |
|---|---|
| `wgray`, `rgray` to first synchronizer stage | Bounded delay, and skew between bits below one source clock period |
| First to second synchronizer stage | Placed close together (`ASYNC_REG`), no logic between |
| Storage to `rd_data` | Bounded delay (about one read period is conservative) |
| `rst_n` to reset synchronizers | False path; release inside each domain is timed normally |

[`constraints/async_fifo_example.xdc`](../constraints/async_fifo_example.xdc) shows these for Vivado. **It has not been run.** Two points from AMD's UG903: bus skew is an assertion that does not alter other timing exceptions, and it is reported by `report_bus_skew`, not the timing summary.
