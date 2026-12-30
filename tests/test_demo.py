"""Interview demo: fill with the reader paused, restart it, stream across wraparound.

Run with `make demo`. It prints a narrative and writes the VCD used for the
waveform figure. The same checker as the regression is active throughout.
"""

import cocotb
from fifo_bench import Bench


@cocotb.test
async def demo(dut):
    tb = Bench(dut, 10_000, 14_000, rd_phase=3_000)
    say = lambda text: dut._log.info("DEMO %7.1f ns  %s", tb.now / 1000, text)
    words = iter(range(0xA001, 0xB000))
    tb.next_data = lambda: next(words)

    await tb.start()
    say(f"both domains active, DEPTH={tb.depth}")

    tb.write_until(3 * tb.depth)
    await tb.run(lambda: tb.nw == 1, "first write")
    say("first write accepted; rd_empty is still 1 because the write pointer is crossing")
    await tb.run(lambda: not tb.s["empty"], "empty clears")
    say(f"rd_empty clears; {tb.nw} words written so far, reader still paused")
    await tb.run(lambda: tb.s["full"], "full")
    say(f"reader paused, {len(tb.q)} words stored: wr_full=1")
    await tb.edges(wr=4)
    say(f"{tb.stats['blocked_w']} more write requests were blocked; pointer still {tb.s['wbin']}")

    tb.want_read = lambda: True
    await tb.run(lambda: tb.nr == 1, "first read")
    say(f"reader restarted, first word {tb.received[0]:#06x}; wr_full is still {tb.s['full']}")
    edges = 0
    while tb.s["full"]:
        w, _ = await tb.step()
        edges += w == "rise"
    say(f"wr_full clears on write-clock edge {edges} after that first read")
    await tb.run(lambda: tb.nr == 3 * tb.depth, "24 words")
    await tb.drain()

    assert tb.received == list(range(0xA001, 0xA001 + 3 * tb.depth))
    say(f"{tb.nr} words read in order, {tb.received[0]:#06x}..{tb.received[-1]:#06x}; "
        f"storage wrapped {tb.nr // tb.depth} times, final pointers {tb.s['wbin']}/{tb.s['rbin']}")
    tb.report("demo")
