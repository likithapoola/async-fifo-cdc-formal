#!/usr/bin/env python3
"""Show that the checks catch real bugs.

For each patch in formal/mutations/ (one intentionally injected defect each):
  1. apply it to a copy of rtl/ under build/mutants/,
  2. require SymbiYosys to refute the expected assertion,
  3. require the simulation scoreboard to fail with the expected message.
Then rerun the same formal job and simulation tests on the clean RTL.
The rtl/ directory itself is never modified.

Traces are kept in docs/evidence/counterexamples/.
"""

import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVIDENCE = ROOT / "docs" / "evidence" / "counterexamples"

# mutant: (assertion that must fail, simulation test, scoreboard message)
EXPECT = {
    "m1_read_ptr_when_empty": ("a_rd_inhibit", "overfill_and_empty_read", "RPTR:"),
    "m2_wrong_read_entry": ("a_data_order", "smoke", "DATA:"),
    "m3_full_compare": ("a_full_safe", "fill_drain_wrap", "FULL:"),
}


def sh(cmd, cwd=ROOT):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)


def simulate(rtl, test, tag):
    out = sh([sys.executable, "tests/run.py", "--config", "4x16", "--rtl", str(rtl), "--filter", test, "--tag", tag])
    log = ROOT / "build" / tag / "d4_w16" / "sim.log"
    return out.returncode, (log.read_text() if log.exists() else out.stdout + out.stderr)


def main():
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    ok = True

    def check(cond, text):
        nonlocal ok
        ok &= bool(cond)
        print(("ok    " if cond else "WRONG ") + text, flush=True)

    for name, (prop, test, message) in EXPECT.items():
        rtl = ROOT / "build" / "mutants" / name
        shutil.rmtree(rtl, ignore_errors=True)
        shutil.copytree(ROOT / "rtl", rtl)
        applied = sh(["patch", "-p1", "-i", str(ROOT / "formal" / "mutations" / f"{name}.patch")], cwd=rtl)
        check(applied.returncode == 0, f"{name}: patch applies to a copy of rtl/")

        sby = sh(["sby", "-f", "mutants.sby", name], cwd=ROOT / "formal")
        failed = sorted(set(re.findall(r"failed assertion fv_async_fifo\.(\w+) .*?step (\d+)", sby.stdout)))
        check(sby.returncode == 0 and prop in [p for p, _ in failed],
              f"{name}: formal refutes {prop} (failed: {', '.join(f'{p} at step {s}' for p, s in failed) or 'none'})")
        trace = ROOT / "formal" / f"mutants_{name}" / "engine_0" / "trace.vcd"
        if trace.exists():
            shutil.copy(trace, EVIDENCE / f"{name}.vcd")

        rc, log = simulate(rtl, test, f"mutants/sim_{name}")
        hit = re.search(rf"AssertionError: ({message}.*)", log)
        check(rc != 0 and hit, f"{name}: simulation '{test}' fails with: {hit.group(1) if hit else 'NOT FOUND'}")

    clean = sh(["sby", "-f", "fifo.sby", "prove_d4_w2"], cwd=ROOT / "formal")
    check(clean.returncode == 0 and "DONE (PASS" in clean.stdout, "clean RTL: formal prove_d4_w2 passes again")
    tests = "|".join(t for _, t, _ in EXPECT.values())
    rc, _ = simulate(ROOT / "rtl", tests, "mutants/sim_clean")
    check(rc == 0, f"clean RTL: simulation passes again ({tests})")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
