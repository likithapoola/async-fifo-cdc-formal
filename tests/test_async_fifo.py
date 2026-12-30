"""Directed and seeded random tests. All checking lives in fifo_bench.Bench."""

import os

import cocotb
from fifo_bench import FRESH, Bench

# name: (wr_period, rd_period, wr_phase, rd_phase) in ps
CLOCKS = {
    "wr_faster": (4_000, 11_000, 0, 700),
    "rd_faster": (11_000, 4_000, 700, 0),
    "equal_phase_0": (10_000, 10_000, 0, 0),
    "equal_phase_90": (10_000, 10_000, 0, 2_500),
    "equal_phase_180": (10_000, 10_000, 0, 5_000),
    "ratio_2_to_1_aligned": (5_000, 10_000, 0, 2_500),  # every rd edge meets a wr edge
    "slow_drift": (10_000, 10_100, 0, 0),
}
SEEDS = [int(s) for s in os.environ.get("FIFO_SEEDS", "1,2,3,4,5").split(",")]


async def fill(tb):
    """Fill to DEPTH with the reader idle."""
    tb.want_read = lambda: False
    tb.write_until(tb.nw + tb.depth - len(tb.q))
    await tb.run(lambda: len(tb.q) == tb.depth, "fill")
    assert tb.s["full"]


@cocotb.test
async def smoke(dut):
    """Two unrelated clocks, a handful of words."""
    tb = Bench(dut, 10_000, 14_000, rd_phase=300)
    await tb.start()
    tb.write_until(5)
    tb.want_read = lambda: True
    await tb.run(lambda: tb.nr == 5, "five words through")
    tb.report("smoke")


@cocotb.test
@cocotb.parametrize(clocks=list(CLOCKS))
async def fill_drain_wrap(dut, clocks):
    """Fill and drain completely six times: 3 full pointer wraps, 6 memory wraps."""
    tb = Bench(dut, *CLOCKS[clocks])
    await tb.start()
    for _ in range(6):
        await fill(tb)
        await tb.drain()
    assert tb.nw == tb.nr == 6 * tb.depth > 2 * (2 * tb.depth)
    tb.report("fill_drain_wrap", clocks=clocks)


@cocotb.test
@cocotb.parametrize(clocks=list(CLOCKS))
async def streaming(dut, clocks):
    """Both sides always requesting."""
    tb = Bench(dut, *CLOCKS[clocks])
    await tb.start()
    total = 40 * tb.depth
    tb.write_until(total)
    tb.want_read = lambda: True
    await tb.run(lambda: tb.nr == 1, "first word")
    start = tb.rd_edges
    await tb.run(lambda: tb.nr == total, "stream", max_edges=20 * total)
    words_per_edge = round((total - 1) / (tb.rd_edges - start), 3)
    if clocks == "wr_faster":
        assert tb.stats["blocked_w"] > 0 and tb.stats["max_skip_w2r"] > 1
    if clocks == "rd_faster":
        assert tb.stats["blocked_r"] > 0
    if clocks.startswith("equal_phase"):
        # The pointer round trip takes about six edges. Eight entries cover it,
        # four do not, so DEPTH=4 alternates between full and empty.
        assert words_per_edge == 1.0 if tb.depth >= 8 else words_per_edge < 1.0
    tb.report("streaming", clocks=clocks, words_per_rd_edge=words_per_edge)


@cocotb.test
@cocotb.parametrize(clocks=["equal_phase_0", "ratio_2_to_1_aligned"])
async def same_edge_accepts(dut, clocks):
    """A write and a read accepted on coincident edges, at every depth."""
    tb = Bench(dut, *CLOCKS[clocks])
    await tb.start()
    for _ in range(3 * tb.depth):
        tb.idle()
        tb.write_until(tb.nw + tb.depth // 2 - len(tb.q))
        await tb.run(lambda: len(tb.q) == tb.depth // 2, "half full")
        await tb.edges(wr=4, rd=4)  # let both views settle
        nw, nr = tb.nw + 1, tb.nr + 1
        tb.want_write = lambda: tb.nw < nw and tb.wclk.next_rise == tb.rclk.next_rise
        tb.want_read = lambda: tb.nr < nr
        await tb.run(lambda: tb.nw == nw and tb.nr == nr, "one write and one read")
    assert tb.stats["coincident_accepts"] == 3 * tb.depth
    await tb.drain()
    tb.report("same_edge_accepts", clocks=clocks)


@cocotb.test
@cocotb.parametrize(clocks=["wr_faster", "rd_faster", "equal_phase_0", "equal_phase_90"])
async def bursts_and_pauses(dut, clocks):
    """Bursts of random length on each side, separated by random pauses."""
    tb = Bench(dut, *CLOCKS[clocks], seed=99)
    await tb.start()

    def bursty():
        state = {"on": False, "left": 0}

        def want():
            if state["left"] == 0:
                state["on"] = not state["on"]
                state["left"] = tb.rng.randint(1, 2 * tb.depth)
            state["left"] -= 1
            return state["on"]

        return want

    total = 30 * tb.depth
    burst_w, tb.want_read = bursty(), bursty()
    tb.want_write = lambda: tb.nw < total and burst_w()
    await tb.run(lambda: tb.nr == total, "bursts", max_edges=60 * total)
    tb.report("bursts_and_pauses", clocks=clocks)


@cocotb.test
@cocotb.parametrize(clocks=["wr_faster", "rd_faster", "equal_phase_0"])
async def overfill_and_empty_read(dut, clocks):
    """Blocked requests change neither pointers nor storage."""
    tb = Bench(dut, *CLOCKS[clocks])
    await tb.start()

    tb.want_read = lambda: True
    await tb.edges(rd=8)
    assert tb.nr == 0 and tb.stats["blocked_r"] >= 7

    await fill(tb)
    await tb.edges(wr=2)
    before, wbin = tb.mem(), tb.s["wbin"]
    blocked = tb.stats["blocked_w"]
    tb.want_write = lambda: True
    await tb.edges(wr=8)
    assert tb.stats["blocked_w"] >= blocked + 7
    assert tb.mem() == before and tb.s["wbin"] == wbin, "blocked write changed storage or pointer"
    await tb.drain()
    tb.report("overfill_and_empty_read", clocks=clocks)


@cocotb.test
@cocotb.parametrize(clocks=list(CLOCKS))
async def flag_latency(dut, clocks):
    """full clears, and empty clears, on exactly the third local edge."""
    tb = Bench(dut, *CLOCKS[clocks])
    await tb.start()

    async def edges_until(flag, clk):
        n = 0
        while tb.s[flag]:
            w, r = await tb.step()
            n += (w if clk == "w" else r) == "rise"
            assert n <= FRESH, f"{flag} did not clear in {FRESH} edges"
        return n

    tb.write_until(1)
    await tb.run(lambda: tb.nw == 1, "first write")
    empty_edges = await edges_until("empty", "r")
    await fill(tb)
    target = tb.nr + 1
    tb.want_read = lambda: tb.nr < target
    await tb.run(lambda: tb.nr == target, "one read")
    full_edges = await edges_until("full", "w")
    assert (empty_edges, full_edges) == (3, 3)
    await tb.drain()
    tb.report("flag_latency", clocks=clocks, empty_edges=empty_edges, full_edges=full_edges)


@cocotb.test
async def stopped_clocks(dut):
    """One clock stops completely while the other keeps running."""
    tb = Bench(dut, 6_000, 9_000, rd_phase=100)
    await tb.start()
    tb.rclk.running = False
    await fill(tb)
    tb.want_write = lambda: True
    await tb.edges(wr=20)
    assert len(tb.q) == tb.depth and tb.s["full"]
    tb.want_write = lambda: False
    await tb.edges(wr=2)
    tb.rclk.running = True
    tb.wclk.running = False
    tb.want_read = lambda: True
    await tb.run(lambda: not tb.q and tb.s["empty"], "drain with wr_clk stopped")
    await tb.edges(rd=10)
    tb.wclk.running = True
    await fill(tb)
    await tb.drain()
    tb.report("stopped_clocks")


@cocotb.test
@cocotb.parametrize(clocks=["wr_faster", "rd_faster", "equal_phase_0"], clocks_stopped=[False, True])
async def reset_nonempty(dut, clocks, clocks_stopped):
    """Reset discards contents; old words never appear afterwards."""
    tb = Bench(dut, *CLOCKS[clocks])
    await tb.start()
    # Leave the pointers mid-range so the reset has something to clear.
    tb.write_until(tb.depth + 1)
    tb.want_read = lambda: tb.nr < 3
    await tb.run(lambda: tb.nw == tb.depth + 1 and tb.nr == 3, "partial traffic")
    tb.idle()
    await tb.edges(wr=2, rd=2)
    stale = tb.mem()
    assert len(tb.q) == tb.depth - 2

    if clocks_stopped:
        tb.wclk.running = tb.rclk.running = False
        while tb.wclk.level or tb.rclk.level:
            await tb.step()
    await tb.set_reset(0)
    assert tb.stats["flushed"] == tb.depth - 2
    assert tb.mem() == stale, "reset is not expected to clear the storage array"
    tb.wclk.running = tb.rclk.running = True
    if not clocks_stopped:
        await tb.edges(wr=3, rd=3)
    await tb.set_reset(1)
    await tb.run(lambda: tb.s["wa"] and tb.s["ra"], "both domains active")

    # Read attempts on the flushed FIFO must return nothing.
    blocked = tb.stats["blocked_r"]
    tb.want_read = lambda: True
    await tb.edges(rd=10)
    assert tb.nr == 0 and tb.stats["blocked_r"] >= blocked + 9

    # A fresh word that differs from the stale word in the same slot.
    fresh = ~stale[0] & tb.mask
    tb.pending = fresh
    tb.write_until(1)
    await tb.run(lambda: tb.nr == 1, "fresh word")
    assert tb.received[-1] == fresh == tb.s["rd"]
    await fill(tb)
    await tb.drain()
    tb.report("reset_nonempty", clocks=clocks, clocks_stopped=clocks_stopped)


@cocotb.test
@cocotb.parametrize(first=["write", "read"])
async def release_order(dut, first):
    """Either domain may become active first and must behave alone."""
    tb = Bench(dut, 8_000, 8_600)
    await tb.start(release=False)
    late = tb.rclk if first == "write" else tb.wclk
    late.running = False
    await tb.set_reset(1)
    tb.want_read = lambda: True
    if first == "write":
        tb.write_until(tb.depth)
        await tb.run(lambda: tb.s["full"], "fill before the read domain is active")
        assert not tb.s["ra"] and tb.nw == tb.depth
    else:
        await tb.edges(rd=10)
        assert tb.s["ra"] and not tb.s["wa"] and tb.nr == 0
        tb.write_until(tb.depth)
    late.running = True
    await tb.run(lambda: tb.nr == tb.depth, "all words through")
    tb.report("release_order", first=first)


@cocotb.test
@cocotb.parametrize(seed=SEEDS)
async def random_traffic(dut, seed):
    """Random periods, phases, enable rates, clock pauses and resets."""
    import random

    r = random.Random(seed)
    tb = Bench(dut, 2 * r.randint(1_500, 7_500), 2 * r.randint(1_500, 7_500),
               r.randint(0, 5_000), r.randint(0, 5_000), seed=seed + 1_000_000)
    await tb.start()
    p = {"w": 0.5, "r": 0.5}
    tb.want_write = lambda: tb.rng.random() < p["w"]
    tb.want_read = lambda: tb.rng.random() < p["r"]
    while tb.stats["accepted_r"] < 2_000:
        p["w"], p["r"] = r.choice([0.1, 0.5, 0.9, 1.0]), r.choice([0.1, 0.5, 0.9, 1.0])
        pause = r.random()
        tb.wclk.running = not pause < 0.05
        tb.rclk.running = not 0.05 <= pause < 0.10
        for _ in range(r.randint(20, 200)):
            await tb.step()
        tb.wclk.running = tb.rclk.running = True
        if r.random() < 0.05:
            await tb.set_reset(0, offset=r.randint(1, 3_000))
            for _ in range(r.randint(0, 12)):
                await tb.step()
            await tb.set_reset(1, offset=r.randint(1, 3_000))
    await tb.drain()
    s = tb.stats
    assert s["accepted_w"] == s["accepted_r"] + s["flushed"]
    dut._log.info("SEED=%d accepted_writes=%d accepted_reads=%d flushed=%d",
                  seed, s["accepted_w"], s["accepted_r"], s["flushed"])
    tb.report("random_traffic", seed=seed)
