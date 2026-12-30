# Interview walkthrough

## Before you start

```
make demo        # prints the story below and writes build/demo/d8_w16/dump.vcd
make mutants     # refreshes the counterexample traces
```

Have open: `rtl/async_fifo.sv`, `docs/img/flag_latency.png`, `docs/img/counterexample_m2.png`.

## Five minutes

**0:00 – The problem.** "Two blocks run on unrelated clocks and need to pass data. A flip-flop that samples a changing signal can go metastable, and a multi-bit bus can be captured half old, half new. The FIFO keeps data still in a shared memory and passes only pointers between clocks."

**0:45 – The wrap bit.** "With 8 entries I need 3 address bits, but equal addresses could mean empty or full. A fourth bit records the lap. Equal pointers mean empty; eight apart means full. In Gray code, eight apart looks like the top *two* bits inverted, not one. One of my injected bugs is exactly that mistake."

**1:30 – The two synchronizers.** "Each pointer crosses in Gray code through two flip-flops. One bit changes per step, so a badly timed capture gives the old or the new pointer, and both are safe. The second flip-flop gives the first time to settle. The Gray value must come straight from a register, because glitches in an XOR could be captured."

**2:15 – Flag latency** (show `flag_latency.png`). "After a write, `rd_empty` clears on the third read edge: stage one, stage two, flag register. `wr_full` does the same in the other direction. The flags can be late, but only in the safe direction. The cost is throughput: with equal clocks, depth 8 streams every cycle and depth 4 only about half."

**3:00 – Reset contract.** "Reset asserts immediately, even with stopped clocks, and releases on each domain's second edge. Either side can wake first. Memory is not cleared: the pointers go to zero, so old data is unreachable. My test proves it by writing a word that differs from the stale one."

**3:45 – Verification.** "Simulation checks every edge against a queue. Formal goes further: both clocks are free inputs, so every ratio, phase and pause is included. Data ordering is proved without a time bound for the default 16-bit, depth-8 configuration. The only assumption is that reset starts low."

**4:30 – Show it can fail** (show `counterexample_m2.png`), then finish with the limits: "These are digital proofs. They don't cover metastability or wire skew. Those need `ASYNC_REG`, bus-skew constraints and a CDC report, which I have written as an example but not run."

## The demo

`make demo` prints this, with `DEPTH=8`, a 10 ns write clock and a 14 ns read clock:

| Time | Event |
|---|---|
| 65 ns | First write accepted; `rd_empty` still 1 |
| 94 ns | `rd_empty` clears |
| 135 ns | Reader paused, 8 words stored, `wr_full` = 1 |
| 175 ns | 4 more writes blocked, pointer unchanged |
| 192 ns | Reader restarts, first word `0xa001`; `wr_full` still 1 |
| 215 ns | `wr_full` clears, 3 write edges later |
| 525 ns | 24 words read in order, `0xa001` to `0xa018`; storage wrapped 3 times |

![Flag latency](img/flag_latency.png)

## Counterexample walkthrough

**This is an intentionally injected defect.** Patch `m2` changes one line, so the memory is addressed with the *next* read pointer:

```diff
-      .raddr(rbin[ADDR_W-1:0]),
+      .raddr(rbin_next[ADDR_W-1:0]),
```

It looks plausible, because the flags do use the next pointer. The design still counts correctly and no flag misbehaves.

![Counterexample](img/counterexample_m2.png)

1. **Step 4:** the write domain becomes active on its second clock edge.
2. **Step 6:** a write of `10` is accepted. The ghost queue holds one word.
3. **Steps 7, 9, 11:** three read edges carry the write pointer across, and `rd_empty` clears.
4. **Step 13:** a read is accepted. `rbin` is 0, but the broken port already looks at slot 1, which was never written. The ghost queue expects `10` and the design returns `00`, so `a_data_order` fails.

Points worth making:

- The solver found this with **one** write and **one** read. It is the shortest possible failure.
- Only `a_data_order` fails. Pointer and flag checks alone would have missed the bug.
- The same bug fails the simulation scoreboard, and the clean design passes both again.

The raw trace is `docs/evidence/counterexamples/m2_wrong_read_entry.vcd`; any VCD viewer opens it.

## Likely questions

- **Why not synchronize the data?** Bits could resolve on different edges and mix two words. Data stays still while it is read, so only the pointer needs to cross.
- **Can the synchronized pointer skip values?** Yes, when the other clock is faster. Each *capture* still sees at most one bit in motion, which is what matters.
- **Why must depth be a power of two?** So the Gray sequence stays one-bit when it wraps.
- **Why does induction need helper invariants?** It starts from an arbitrary state, including impossible ones. The helpers rule those out, and they are proved too. A separate PDR proof at depth 4 uses none.
- **Would these proofs catch a missing bus-skew constraint?** No. That is a physical property.
