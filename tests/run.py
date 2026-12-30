#!/usr/bin/env python3
"""Build and run the cocotb/Verilator regression.

  run.py                      full matrix
  run.py --config 8x16        one DEPTHxWIDTH configuration
  run.py --filter smoke       tests whose name matches a regex
  run.py --seeds 11,12,13     seeds for random_traffic
  run.py --rtl DIR            use another RTL directory (mutation runs)
"""

import argparse
import json
import os
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from cocotb_tools.runner import get_runner

ROOT = Path(__file__).resolve().parent.parent
MATRIX = [(4, 1), (4, 16), (8, 1), (8, 16), (16, 1), (16, 16)]
SOURCES = ["reset_sync.sv", "gray_sync.sv", "fifo_mem.sv", "async_fifo.sv"]
DEFAULT_SEEDS = "1,2,3,4,5"
DEFAULT_CONFIG_SEEDS = "1,2,3,4,5,6,7,8,9,10"  # DEPTH=8, DATA_WIDTH=16


# Verilator's makefiles call "python3". It must be this interpreter, because
# cocotb exports a PYTHONPATH that only matches this version.
os.environ["PATH"] = str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"]


def run(depth, width, args):
    build = ROOT / "build" / args.tag / f"d{depth}_w{width}"
    build.mkdir(parents=True, exist_ok=True)
    results = build / "results.jsonl"
    results.unlink(missing_ok=True)
    seeds = args.seeds or (DEFAULT_CONFIG_SEEDS if (depth, width) == (8, 16) else DEFAULT_SEEDS)

    runner = get_runner("verilator")
    runner.build(
        sources=[Path(args.rtl).resolve() / s for s in SOURCES],
        hdl_toplevel="async_fifo",
        parameters={"DEPTH": depth, "DATA_WIDTH": width},
        # Randomize uninitialized state so nothing relies on zeroed storage.
        build_args=["-Wall", "--x-initial", "unique", "--x-assign", "unique"],
        timescale=("1ps", "1ps"),
        waves=args.waves,
        always=True,
        build_dir=build,
        log_file=build / "build.log",
    )
    xml = runner.test(
        hdl_toplevel="async_fifo",
        test_module=args.module,
        test_dir=build,  # dump.vcd is written here
        build_dir=build,
        waves=args.waves,
        plusargs=["+verilator+rand+reset+2", "+verilator+seed+1"],
        extra_env={
            "FIFO_DEPTH": str(depth), "FIFO_WIDTH": str(width), "FIFO_SEEDS": seeds,
            "FIFO_RESULTS": str(results), "PYTHONPATH": str(ROOT / "tests"),
            "COCOTB_ANSI_OUTPUT": "0",
        },
        test_filter=args.filter,
        results_xml=str(build / "results.xml"),
        log_file=build / "sim.log",
    )
    cases = list(ET.parse(xml).getroot().iter("testcase"))
    failed = [c.get("name") for c in cases if c.find("failure") is not None or c.find("error") is not None]
    rows = [json.loads(line) for line in results.read_text().splitlines()] if results.exists() else []
    print(f"DEPTH={depth:<3} WIDTH={width:<3} tests={len(cases):<3} failed={len(failed):<3} "
          f"writes={sum(r['accepted_w'] for r in rows):<6} reads={sum(r['accepted_r'] for r in rows)}")
    for name in failed:
        print("   FAILED", name)
    return len(cases), failed


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", help="DEPTHxWIDTH, for example 8x16")
    ap.add_argument("--filter")
    ap.add_argument("--seeds")
    ap.add_argument("--module", default="test_async_fifo")
    ap.add_argument("--rtl", default=ROOT / "rtl")
    ap.add_argument("--tag", default="sim", help="subdirectory of build/")
    ap.add_argument("--waves", action="store_true")
    args = ap.parse_args()

    configs = [tuple(map(int, args.config.split("x")))] if args.config else MATRIX
    total, bad = 0, 0
    for depth, width in configs:
        n, failed = run(depth, width, args)
        total += n
        bad += len(failed)
    print(f"TOTAL tests={total} failed={bad}")
    sys.exit(1 if bad or not total else 0)


if __name__ == "__main__":
    main()
