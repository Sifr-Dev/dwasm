#!/usr/bin/env python3
"""Equivalence check between the Python compiler and the wasm-resident compiler.

For every example program this script compiles the source twice: once with the
Python compiler kept in reference/, and once with the compiler written in D,
built to wasm and executed by wasmtime. The two modules must be byte
identical. Each module produced by the wasm compiler is then run under wasmtime
and its output compared with the Python compiler's own evaluation of the source.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DWASM = os.path.join(ROOT, "reference")
sys.path.insert(0, DWASM)

from dwasm.check import check  # noqa: E402
from dwasm.codegen import compile_program  # noqa: E402
from dwasm.interp import run_with_partial_output  # noqa: E402
from dwasm.parser import parse  # noqa: E402

WASM_COMPILER = os.path.join(ROOT, "dist", "dwc.wasm")


def wasmtime():
    for candidate in (os.environ.get("WASMTIME"), shutil.which("wasmtime"),
                      os.path.expanduser("~/bin/wasmtime")):
        if candidate and os.path.exists(candidate):
            return candidate
    raise SystemExit("wasmtime not found")


def compile_with_wasm(runtime, source_bytes):
    proc = subprocess.run([runtime, "run", WASM_COMPILER], input=source_bytes,
                          capture_output=True, timeout=120)
    if proc.returncode != 0:
        raise SystemExit("wasm compiler failed: %s" % proc.stderr.decode("utf-8", "replace"))
    return proc.stdout


def main():
    runtime = wasmtime()
    version = subprocess.run([runtime, "--version"], capture_output=True, text=True).stdout.strip()
    names = sorted(n for n in os.listdir(os.path.join(ROOT, "examples")) if n.endswith(".dw"))
    results = []
    failures = 0
    with tempfile.TemporaryDirectory() as workdir:
        for name in names:
            path = os.path.join(ROOT, "examples", name)
            source_bytes = open(path, "rb").read()
            source_text = source_bytes.decode("utf-8")
            python_module = compile_program(check(parse(source_text)))
            wasm_module = compile_with_wasm(runtime, source_bytes)
            identical = python_module == wasm_module
            module_path = os.path.join(workdir, "m.wasm")
            with open(module_path, "wb") as handle:
                handle.write(wasm_module)
            valid = True
            if shutil.which("wasm-tools"):
                valid = subprocess.run(["wasm-tools", "validate", module_path], capture_output=True).returncode == 0
            run = subprocess.run([runtime, "run", module_path], capture_output=True, text=True, timeout=60)
            interp_out, trap = run_with_partial_output(check(parse(source_text)))
            output_matches = (run.stdout == interp_out) and ((run.returncode != 0) == (trap is not None))
            entry = {
                "example": name,
                "bytes": len(wasm_module),
                "byte_identical": identical,
                "output_matches": output_matches,
                "trapped": run.returncode != 0,
            }
            if not valid:
                print("wasm-tools validate refused", name)
            if not (identical and output_matches and valid):
                failures += 1
            results.append(entry)
    large = os.path.join(ROOT, "bench", "large.dw")
    if not os.path.exists(large):
        subprocess.run([sys.executable, os.path.join(ROOT, "bench", "gen.py")], check=True)
    if os.path.exists(large):
        text = open(large, "rb").read()
        same = compile_with_wasm(runtime, text) == compile_program(check(parse(text.decode("utf-8"))))
        print("large input (%d bytes) byte identical: %s" % (len(text), same))
        if not same:
            failures += 1
    report = {
        "schema": "dwasm.equivalence.v1",
        "runtime": version,
        "compiler_module_bytes": os.path.getsize(WASM_COMPILER),
        "examples": len(results),
        "passing": len(results) - failures,
        "failures": failures,
        "results": results,
    }
    with open(os.path.join(HERE, "results.json"), "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2, sort_keys=True)
        handle.write("\n")
    print("%d examples, %d passing, %d failing" % (report["examples"], report["passing"], failures))
    for entry in results:
        print("  %-16s identical=%s output=%s (%d bytes)" % (
            entry["example"], entry["byte_identical"], entry["output_matches"], entry["bytes"]))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
