# async-fifo-cdc-formal
#
# Tool locations. Override on the command line, for example:
#   make PY=python3 OSS= lint
PY  ?= .tools/py/bin/python
OSS ?= $(CURDIR)/.tools/oss-cad-suite/bin

# The OSS CAD Suite goes last so an installed Verilator is preferred.
export PATH := $(PATH):$(OSS)

RTL    := rtl/reset_sync.sv rtl/gray_sync.sv rtl/fifo_mem.sv rtl/async_fifo.sv
SEEDS  ?= 1,2,3,4,5,6,7,8,9,10
CONFIG ?= 8x16
LINT   := verilator --lint-only -Wall --quiet --top-module async_fifo

.PHONY: help versions lint config-check synth smoke sim directed seeds demo \
        probe prove pdr bmc cover formal mutants figures report quick all clean

help:
	@echo "lint config-check synth | smoke directed seeds sim demo | probe prove pdr bmc cover formal | mutants figures report | quick all clean"

versions:
	@# One shell line: make 3.81 (macOS) ignores the PATH above for bare commands.
	@verilator --version; \
	$(PY) -c "import sys, cocotb; print('Python', sys.version.split()[0], '/ cocotb', cocotb.__version__)"; \
	yosys -V; sby --version; yices-smt2 --version | head -1; echo "Bitwuzla $$(bitwuzla --version)"

lint:
	@for d in 4 8 16; do for w in 1 16; do \
	  $(LINT) -GDEPTH=$$d -GDATA_WIDTH=$$w $(RTL) && \
	  $(LINT) -DFORMAL -GDEPTH=$$d -GDATA_WIDTH=$$w $(RTL) || exit 1; \
	  echo "lint clean: DEPTH=$$d DATA_WIDTH=$$w"; done; done

# Unsupported parameters must stop elaboration with the documented message.
config-check:
	@for p in DEPTH=0 DEPTH=1 DEPTH=2 DEPTH=3 DEPTH=6 DEPTH=12 DEPTH=-8 DATA_WIDTH=0 DATA_WIDTH=-1; do \
	  if out=$$($(LINT) -G$$p $(RTL) 2>&1); then echo "NOT REJECTED: $$p"; exit 1; fi; \
	  echo "$$out" | grep -q "async_fifo: $${p%%=*} must be" || { echo "WRONG MESSAGE: $$p"; exit 1; }; \
	  echo "rejected: $$p"; done

# Generic synthesizability and memory inference. This is not a timing result.
synth:
	@mkdir -p build
	@true; yosys -q -l build/synth.log -p "read_verilog -sv $(RTL); synth_xilinx -family xc7 -top async_fifo; check -assert; stat"
	@awk '/design hierarchy/ {p = 1} p' build/synth.log | grep -E "cells|FD|RAM32|LUT|CARRY"

smoke:
	$(PY) tests/run.py --config $(CONFIG) --filter smoke --tag smoke
directed:
	$(PY) tests/run.py --config $(CONFIG) --filter '^(?!.*random_traffic)' --tag directed
seeds:
	$(PY) tests/run.py --config $(CONFIG) --filter random_traffic --seeds $(SEEDS) --tag seeds
	@grep -h "SEED=" build/seeds/*/sim.log
sim:
	$(PY) tests/run.py
demo:
	$(PY) tests/run.py --config 8x16 --module test_demo --tag demo --waves
	@grep -h "DEMO" build/demo/*/sim.log

probe:
	cd formal && sby -f probe.sby
prove:
	cd formal && sby -f fifo.sby prove_d4_w2 prove_d8_w2 prove_d8_w16 prove_d16_w1
pdr:
	cd formal && sby -f fifo.sby pdr_d4_w1
bmc:
	cd formal && sby -f fifo.sby bmc_d4_w2 bmc_d8_w1
cover:
	cd formal && sby -f fifo.sby cover_d4_w2 cover_d8_w2
formal: probe prove pdr bmc cover

mutants:
	$(PY) scripts/mutants.py
figures: demo
	$(PY) scripts/wave.py latency
	$(PY) scripts/wave.py cex

# Regenerate docs/evidence/*.md from the latest sim and formal runs.
report:
	$(PY) scripts/report.py

quick: lint config-check smoke probe
	cd formal && sby -f fifo.sby prove_d4_w2 cover_d4_w2
all: lint config-check synth sim formal mutants figures report

clean:
	rm -rf build formal/probe_*/ formal/fifo_*/ formal/mutants_*/ formal/probe formal/fifo formal/mutants
