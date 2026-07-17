PYTHON ?= python3

.PHONY: lean paper chrome ddc prove all bootstrap verify gate bench bench-setup clean

all: bootstrap

# seed -> stage 1 -> stage 2 -> stage 3, stage 2 == stage 3, writes dist/dwc.wasm
bootstrap:
	sh tools/build.sh
	$(PYTHON) tools/bootstrap.py

verify: bootstrap
	$(PYTHON) tools/gates.py

# one gate, by name: make gate G=divshare
gate: bootstrap
	$(PYTHON) tools/gates.py --only $(G)

paper:
	$(PYTHON) tools/make_paper.py

chrome:
	$(PYTHON) verify/chrome.py

bench: bootstrap
	$(PYTHON) bench/run_bench.py

clean:
	rm -f dist/dwc.wasm

bench-setup:
	cd bench/as && npm install

prove:
	$(PYTHON) tools/prove.py
	make ddc

ddc:
	$(PYTHON) tools/ddc.py
	$(PYTHON) conformance/run.py "wasmtime run dist/dwc.wasm"
	$(PYTHON) conformance/run.py "python3 tools/pydwc.py"

# optional: needs Lean 4.15.0 on PATH, not part of make verify
lean:
	sh lean/check.sh
	python3 verify/leanfold.py 1 300
