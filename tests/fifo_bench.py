"""Self-checking two-clock bench for async_fifo.

One coroutine owns simulated time and drives both clocks, so edge order is
deterministic. For every timestamp that contains a rising edge it:

  1. takes the accepted requests from the values sampled before the edge,
  2. drives the clock or clocks (coincident edges are written together),
  3. waits for the design to settle, then samples again,
  4. updates the scoreboard: pop the expected old entry first, then append a
     simultaneous accepted write,
  5. checks outputs and pointers against the model.

Inputs change only on falling edges of their own clock.
"""

import json
import os
import random
from collections import deque

from cocotb.triggers import ReadOnly, Timer

FRESH = 3  # local edges after which a flag must match the true occupancy


def gray(b):
    return b ^ (b >> 1)


def ungray(g):
    b = 0
    while g:
        b ^= g
        g >>= 1
    return b


class Clock:
    """A clock on a fixed phase grid. While stopped it skips pulses and stays low."""

    def __init__(self, period, phase):
        assert period % 2 == 0
        self.half = period // 2
        self.next_t = phase + self.half
        self.level = 0
        self.running = True

    @property
    def next_rise(self):
        return self.next_t + (self.half if self.level else 0)

    def tick(self):
        """Advance past next_t. Returns 'rise', 'fall' or None (skipped)."""
        self.next_t += self.half
        if self.level:
            self.level = 0
            return "fall"
        if self.running:
            self.level = 1
            return "rise"
        self.next_t += self.half
        return None


class Bench:
    def __init__(self, dut, wr_period=10_000, rd_period=10_000, wr_phase=0, rd_phase=0, seed=0):
        self.dut = dut
        self.width = len(dut.wr_data)
        self.mask = (1 << self.width) - 1
        self.ptr_w = len(dut.wbin)
        self.depth = 1 << (self.ptr_w - 1)
        self.ptr_mask = 2 * self.depth - 1
        assert self.depth == int(os.environ.get("FIFO_DEPTH", self.depth))
        assert self.width == int(os.environ.get("FIFO_WIDTH", self.width))

        self.wclk = Clock(wr_period, wr_phase)
        self.rclk = Clock(rd_period, rd_phase)
        self.rng = random.Random(seed)
        self.now = 0

        # Stimulus hooks, evaluated on each falling edge of the local clock.
        self.want_write = lambda: False
        self.want_read = lambda: False
        self.next_data = lambda: self.rng.getrandbits(self.width)
        self.pending = None  # data offered until accepted

        self.stats = dict(accepted_w=0, accepted_r=0, blocked_w=0, blocked_r=0,
                          coincident_edges=0, coincident_accepts=0,
                          resets=0, flushed=0, max_skip_w2r=0, max_skip_r2w=0)
        self.received = []
        self.rd_edges = 0
        self._clear_model()
        self.rst = 0

    # ------------------------------------------------------------------ model
    def _clear_model(self):
        self.q = deque()
        self.nw = self.nr = 0            # accepted since reset
        self.wview = self.rview = 0      # remote pointers as last seen, binary
        self.since_pop = self.since_push = FRESH
        self.rel_w = self.rel_r = 0      # local edges since reset release
        self.last_data = 0

    def _sample(self):
        d = self.dut
        return {
            "wa": int(d.wr_active.value), "we": int(d.wr_en.value), "full": int(d.wr_full.value),
            "wd": int(d.wr_data.value), "ra": int(d.rd_active.value), "re": int(d.rd_en.value),
            "empty": int(d.rd_empty.value), "valid": int(d.rd_valid.value), "rd": int(d.rd_data.value),
            "wbin": int(d.wbin.value), "wgray": int(d.wgray.value),
            "rbin": int(d.rbin.value), "rgray": int(d.rgray.value),
            "w_in_r": int(d.wgray_in_rd.value), "r_in_w": int(d.rgray_in_wr.value),
        }

    def mem(self):
        return [int(self.dut.u_mem.mem[i].value) for i in range(self.depth)]

    # ------------------------------------------------------------------ time
    async def start(self, release=True):
        d = self.dut
        for sig in (d.rst_n, d.wr_clk, d.rd_clk, d.wr_en, d.rd_en, d.wr_data):
            sig.value = 0
        await ReadOnly()
        self.s = self._sample()
        self._check_reset()
        if release:
            await self.edges(wr=2, rd=2)
            await self.set_reset(1)
            await self.run(lambda: self.s["wa"] and self.s["ra"], "both domains active")

    async def _wait_to(self, t):
        await Timer(t - self.now, unit="ps")
        self.now = t

    async def step(self):
        """Advance to the next clock event and check it."""
        t = min(self.wclk.next_t, self.rclk.next_t)
        await self._wait_to(t)
        pre = self.s
        w = self.wclk.tick() if self.wclk.next_t == t else None
        r = self.rclk.tick() if self.rclk.next_t == t else None
        if w is None and r is None:
            return None, None
        if w:
            self.dut.wr_clk.value = self.wclk.level
            if w == "fall":
                self._drive_write()
        if r:
            self.dut.rd_clk.value = self.rclk.level
            if r == "fall":
                self.dut.rd_en.value = int(bool(self.want_read()))
        await ReadOnly()
        self.s = self._sample()
        self._check(pre, self.s, w == "rise", r == "rise")
        return w, r

    def _drive_write(self):
        en = bool(self.want_write())
        if en and self.pending is None:
            self.pending = self.next_data() & self.mask
        self.dut.wr_en.value = int(en)
        # Drive junk while disabled so a stray write is visible in the data.
        self.dut.wr_data.value = self.pending if en else self.rng.getrandbits(self.width)

    async def run(self, until, what, max_edges=2000):
        """Step until the condition holds; fail after max_edges on both clocks."""
        w = r = 0
        while not until():
            a, b = await self.step()
            w += a == "rise"
            r += b == "rise"
            stopped = not (self.wclk.running or self.rclk.running)
            assert not stopped, f"timeout: both clocks stopped while waiting for {what}"
            assert max(w, r) <= max_edges, f"timeout after {w} wr / {r} rd edges: {what}"

    async def edges(self, wr=0, rd=0):
        """Run until at least this many rising edges have occurred on each clock."""
        w = r = 0
        while w < wr or r < rd:
            a, b = await self.step()
            w += a == "rise"
            r += b == "rise"
            assert (w < wr) <= self.wclk.running and (r < rd) <= self.rclk.running

    async def set_reset(self, value, offset=137):
        """Drive rst_n between clock edges (asynchronous to both clocks)."""
        t = self.now + offset
        while min(self.wclk.next_t, self.rclk.next_t) <= t:
            if min(self.wclk.next_t, self.rclk.next_t) == t:
                t += 1
            await self.step()
        await self._wait_to(t)
        self.dut.rst_n.value = value
        self.rst = value
        await ReadOnly()
        self.s = self._sample()
        if not value:
            self.stats["resets"] += 1
            self.stats["flushed"] += len(self.q)
            self._clear_model()
            self._check_reset()  # must clear without waiting for a clock

    # ------------------------------------------------------------------ checks
    def _check_reset(self):
        s = self.s
        zero = {k: s[k] for k in ("wa", "ra", "full", "valid", "rd", "wbin", "wgray",
                                  "rbin", "rgray", "w_in_r", "r_in_w") if s[k]}
        assert not zero and s["empty"] == 1, f"RESET: not cleared: {zero} empty={s['empty']}"

    def _check(self, pre, post, w_rise, r_rise):
        st = self.stats
        if not self.rst:
            self._check_reset()
            return
        push = w_rise and pre["wa"] and pre["we"] and not pre["full"]
        pop = r_rise and pre["ra"] and pre["re"] and not pre["empty"]
        st["blocked_w"] += bool(w_rise and pre["wa"] and pre["we"] and pre["full"])
        st["blocked_r"] += bool(r_rise and pre["ra"] and pre["re"] and pre["empty"])
        st["coincident_edges"] += w_rise and r_rise
        st["coincident_accepts"] += bool(push and pop)

        # Reset release: active on exactly the second local edge.
        self.rel_w += w_rise
        self.rel_r += r_rise
        self.rd_edges += r_rise
        assert post["wa"] == (self.rel_w >= 2), "RELEASE: wr_active timing"
        assert post["ra"] == (self.rel_r >= 2), "RELEASE: rd_active timing"

        # Scoreboard: pop the old entry before appending a simultaneous write.
        if pop:
            assert self.q, "UNDERFLOW: read accepted from an empty FIFO"
            self.last_data = self.q.popleft()
            self.received.append(self.last_data)
            self.nr += 1
            st["accepted_r"] += 1
        if push:
            self.q.append(pre["wd"])
            self.pending = None
            self.nw += 1
            st["accepted_w"] += 1
        assert len(self.q) <= self.depth, "OVERFLOW: more entries than DEPTH"

        # Read port.
        assert post["valid"] == (int(bool(pop)) if r_rise else pre["valid"]), "VALID: not aligned with read accept"
        assert post["rd"] == self.last_data, (
            f"DATA: rd_data={post['rd']:#x} expected {self.last_data:#x} (pop={bool(pop)}, read #{self.nr})")

        # Pointers move only on accepted operations, one Gray bit at a time.
        assert post["wbin"] == self.nw & self.ptr_mask, f"WPTR: {post['wbin']} != accepted {self.nw}"
        assert post["rbin"] == self.nr & self.ptr_mask, f"RPTR: {post['rbin']} != accepted {self.nr}"
        assert post["wgray"] == gray(post["wbin"]) and post["rgray"] == gray(post["rbin"]), "GRAY: encoding"
        assert (post["wgray"] ^ pre["wgray"]).bit_count() == int(bool(push)), "GRAY: write pointer step"
        assert (post["rgray"] ^ pre["rgray"]).bit_count() == int(bool(pop)), "GRAY: read pointer step"

        # Synchronized views may skip values, but only move forward and never
        # pass the real pointer.
        for key, name, src, moved, stat in (("w_in_r", "wview", self.nw, r_rise, "max_skip_w2r"),
                                            ("r_in_w", "rview", self.nr, w_rise, "max_skip_r2w")):
            old = getattr(self, name)
            jump = (ungray(post[key]) - old) & self.ptr_mask
            assert moved or jump == 0, f"SYNC: {key} changed without a local edge"
            assert jump <= src - old, f"SYNC: {key} passed or left the source pointer"
            setattr(self, name, old + jump)
            st[stat] = max(st[stat], jump)

        # Flags: always safe, and exact once the crossing has had time to settle.
        self.since_pop = 0 if pop else self.since_pop + bool(w_rise and pre["wa"])
        self.since_push = 0 if push else self.since_push + bool(r_rise and pre["ra"])
        n = len(self.q)
        assert n != self.depth or post["full"], "FULL: clear while the FIFO is full"
        assert n != 0 or post["empty"], "EMPTY: clear while the FIFO is empty"
        if self.since_pop >= FRESH:
            assert post["full"] == (n == self.depth), "FULL: stale beyond the latency bound"
        if self.since_push >= FRESH and post["ra"]:
            assert post["empty"] == (n == 0), "EMPTY: stale beyond the latency bound"

    # ------------------------------------------------------------------ helpers
    def write_until(self, total):
        """Request writes until `total` have been accepted since reset."""
        self.want_write = lambda: self.nw < total

    def idle(self):
        self.want_write = self.want_read = lambda: False

    async def drain(self):
        self.want_write = lambda: False
        self.want_read = lambda: True
        # Let the current write request finish before judging emptiness.
        await self.edges(wr=2 if self.wclk.running else 0)
        await self.run(lambda: not self.q and self.s["empty"], "drain", max_edges=40 * self.depth + 200)

    def report(self, test, **extra):
        row = dict(test=test, depth=self.depth, width=self.width,
                   wr_period_ps=2 * self.wclk.half, rd_period_ps=2 * self.rclk.half, **extra, **self.stats)
        self.dut._log.info("RESULT %s", json.dumps(row))
        if path := os.environ.get("FIFO_RESULTS"):
            with open(path, "a") as f:
                f.write(json.dumps(row) + "\n")
