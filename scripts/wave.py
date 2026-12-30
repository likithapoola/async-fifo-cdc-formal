#!/usr/bin/env python3
"""Render VCD traces as annotated PNG figures.

  wave.py latency              build/demo VCD  -> docs/img/flag_latency.png
  wave.py cex                  mutant m2 trace -> docs/img/counterexample_m2.png
"""

import os
import sys
from bisect import bisect_right
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("MPLCONFIGDIR", str(ROOT / "build" / "matplotlib"))  # keep the cache in the project

import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

INK, BLUE, GREEN, RED, GRID = "#1f2430", "#2f6db5", "#2a8a57", "#c2413b", "#d9dde3"


class Vcd:
    """Minimal VCD reader: {dotted signal path: ([times], [values])}."""

    def __init__(self, path):
        self.sig, ids, scope, t = {}, {}, [], 0
        lines = iter(Path(path).read_text().splitlines())
        for line in lines:
            f = line.split()
            if not f:
                continue
            if f[0] == "$scope":
                scope.append(f[2])
            elif f[0] == "$upscope":
                scope.pop()
            elif f[0] == "$var":
                series = ids.setdefault(f[3], ([], []))
                self.sig[".".join(scope + [f[4].split("[")[0]])] = series
            elif f[0][0] == "#":
                t = int(f[0][1:])
            elif f[0][0] in "bB" and len(f) == 2:
                self._put(ids.get(f[1]), t, f[0][1:])
            elif f[0][0] in "01xzXZ" and len(f) == 1:
                self._put(ids.get(f[0][1:]), t, f[0][0])
        self.end = t

    @staticmethod
    def _put(series, t, text):
        if series is not None:
            series[0].append(t)
            series[1].append(int(text, 2) if set(text) <= {"0", "1"} else None)

    def find(self, suffix):
        hits = [k for k in self.sig if k == suffix or k.endswith("." + suffix)]
        if not hits:
            raise KeyError(f"{suffix} not in trace")
        return self.sig[min(hits, key=len)]

    def at(self, suffix, t):
        times, values = self.find(suffix)
        i = bisect_right(times, t) - 1
        return values[i] if i >= 0 else None

    def rises(self, suffix, t0, t1):
        times, values = self.find(suffix)
        return [t for i, t in enumerate(times) if i and values[i] == 1 and values[i - 1] == 0 and t0 <= t <= t1]


def draw(ax, vcd, rows, t0, t1, scale):
    """rows: (label, signal, 'bit' or a value formatter, color)."""
    n = len(rows)
    for r, (label, signal, kind, color) in enumerate(rows):
        y = n - 1 - r
        ax.text(-0.01, y + 0.35, label, transform=ax.get_yaxis_transform(), ha="right", va="center",
                fontsize=9, family="monospace", color=INK)
        times, values = vcd.find(signal)
        cuts = [t0] + [t for t in times if t0 < t < t1] + [t1]
        if kind == "bit":
            xs, ys = [], []
            for a, b in zip(cuts, cuts[1:]):
                v = vcd.at(signal, a) or 0
                xs += [a / scale, b / scale]
                ys += [y + 0.7 * v] * 2
            ax.plot(xs, ys, color=color, lw=1.4)
        else:
            merged = []
            for a, b in zip(cuts, cuts[1:]):
                v = vcd.at(signal, a)
                if merged and merged[-1][2] == v:
                    merged[-1][1] = b
                else:
                    merged.append([a, b, v])
            for a, b, v in merged:
                ax.fill_between([a / scale, b / scale], y, y + 0.7, facecolor=color, alpha=0.13,
                                edgecolor=color, lw=1)
                if b - a > (t1 - t0) * 0.018:
                    ax.text((a + b) / 2 / scale, y + 0.34, "?" if v is None else kind(v), ha="center", va="center",
                            fontsize=8, family="monospace", color=INK, clip_on=True)
    ax.set_xlim(t0 / scale, t1 / scale)
    ax.set_ylim(-0.3, n + 0.55)
    ax.set_yticks([])
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.tick_params(labelsize=8)


def mark(ax, x, text, color, top, ha="center"):
    ax.axvline(x, color=color, lw=1, ls="--", alpha=0.8, zorder=0)
    ax.text(x, top, text, color=color, fontsize=8, ha=ha, va="bottom")


def latency():
    v = Vcd(ROOT / "build" / "demo" / "d8_w16" / "dump.vcd")
    dec, hexa, gry = str, (lambda x: f"{x:04X}"), (lambda x: f"{x:04b}")
    fig, axes = plt.subplots(2, 1, figsize=(13, 9.2), gridspec_kw={"hspace": 0.32})

    def panel(ax, title, rows, start, flag, clk, pad):
        times, values = v.find(flag)
        clear = next(t for t, x in zip(times, values) if x == 0 and t > start)
        edges = v.rises(clk, start + 1, clear)
        t0, t1 = start - pad, clear + pad
        draw(ax, v, rows, t0, t1, 1000)
        mark(ax, start / 1000, "pointer moves ", GREEN, len(rows), "right")
        for i, e in enumerate(edges):
            note = [" 1: first stage", " 2: second stage", " 3: flag clears"][i] if len(edges) == 3 else str(i + 1)
            mark(ax, e / 1000, note, RED if e == clear else BLUE, len(rows), "left")
        ax.set_title(title, fontsize=11, loc="left", color=INK, pad=14)
        ax.set_xlabel("simulation time (ns)", fontsize=8)
        print(f"{flag}: source edge {start} ps, {clk} edges {edges}, clear {clear} ps")
        assert len(edges) == 3

    first_write = v.find("async_fifo.wbin")
    t_write = next(t for t, x in zip(*first_write) if x == 1)
    panel(axes[0], "First write reaches the reader: rd_empty clears on the 3rd rd_clk edge", [
        ("wr_clk", "async_fifo.wr_clk", "bit", INK),
        ("wbin", "async_fifo.wbin", dec, GREEN),
        ("wgray", "async_fifo.wgray", gry, GREEN),
        ("rd_clk", "async_fifo.rd_clk", "bit", INK),
        ("u_w2r.meta", "u_w2r.meta", gry, BLUE),
        ("wgray_in_rd", "async_fifo.wgray_in_rd", gry, BLUE),
        ("rd_empty", "async_fifo.rd_empty", "bit", RED),
    ], t_write, "async_fifo.rd_empty", "async_fifo.rd_clk", 16_000)

    t_read = next(t for t, x in zip(*v.find("async_fifo.rbin")) if x == 1)
    panel(axes[1], "First read frees a slot: wr_full clears on the 3rd wr_clk edge", [
        ("rd_clk", "async_fifo.rd_clk", "bit", INK),
        ("rd_valid", "async_fifo.rd_valid", "bit", GREEN),
        ("rd_data", "async_fifo.rd_data", hexa, GREEN),
        ("rgray", "async_fifo.rgray", gry, GREEN),
        ("wr_clk", "async_fifo.wr_clk", "bit", INK),
        ("u_r2w.meta", "u_r2w.meta", gry, BLUE),
        ("rgray_in_wr", "async_fifo.rgray_in_wr", gry, BLUE),
        ("wr_full", "async_fifo.wr_full", "bit", RED),
        ("wbin", "async_fifo.wbin", dec, INK),
    ], t_read, "async_fifo.wr_full", "async_fifo.wr_clk", 16_000)
    save(fig, "flag_latency.png")


def cex():
    v = Vcd(ROOT / "docs" / "evidence" / "counterexamples" / "m2_wrong_read_entry.vcd")
    pop = v.find("fv_async_fifo.pop")
    fail = next(t for t, x in zip(*pop) if x == 1)
    step = 10 if fail % 10 == 0 else 5
    two = lambda x: f"{x:02b}"
    head = v.at("fv_async_fifo.q_r", fail) & 3
    rows = [
        ("rst_n", "fv_async_fifo.rst_n", "bit", INK),
        ("wr_clk", "fv_async_fifo.wr_clk", "bit", INK),
        ("wr_active", "fv_async_fifo.wr_active", "bit", INK),
        ("wr_en", "fv_async_fifo.wr_en", "bit", INK),
        ("wr_data", "fv_async_fifo.wr_data", two, INK),
        ("push (ghost)", "fv_async_fifo.push", "bit", GREEN),
        ("ghost count", "fv_async_fifo.cnt", str, GREEN),
        ("rd_clk", "fv_async_fifo.rd_clk", "bit", INK),
        ("rd_en", "fv_async_fifo.rd_en", "bit", INK),
        ("rd_empty", "fv_async_fifo.rd_empty", "bit", INK),
        ("rbin", "fv_async_fifo.f_rbin", str, INK),
        ("pop (ghost)", "fv_async_fifo.pop", "bit", GREEN),
        ("rd_valid", "fv_async_fifo.rd_valid", "bit", RED),
        ("rd_data", "fv_async_fifo.rd_data", two, RED),
    ]
    fig, ax = plt.subplots(figsize=(13, 6.6))
    draw(ax, v, rows, 0, fail + step, step)
    got = v.at("fv_async_fifo.rd_data", fail)
    mark(ax, fail / step, f"a_data_order fails: expected {head:02b}, got {got:02b} ", RED, len(rows), "right")
    ax.set_xlabel("formal timestep (gclk)", fontsize=9)
    ax.set_title("INTENTIONALLY INJECTED DEFECT m2: read port addressed with rbin_next (DEPTH=4, DATA_WIDTH=2)",
                 fontsize=11, loc="left", color=INK, pad=16)
    print(f"failure at step {fail // step}: expected {head:02b}, got {got:02b}")
    assert head != got
    save(fig, "counterexample_m2.png")


def save(fig, name):
    out = ROOT / "docs" / "img" / name
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=130, bbox_inches="tight", facecolor="white")
    print("wrote", out.relative_to(ROOT))


if __name__ == "__main__":
    {"latency": latency, "cex": cex}[sys.argv[1]]()
