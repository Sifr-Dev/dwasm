#!/usr/bin/env python3
"""Diverse double-compiling of the D compiler (make ddc).

A: the Python compiler in reference/ (no WebAssembly, no D) compiles compiler/dwc.dw.
B: that module, run on wasmtime and on Node, compiles compiler/dwc.dw again.
C: dist/dwc.wasm, built by the seed chain (tools/bootstrap.py).
A == B == C is the check. A and C come from compilers that share no code and no
implementation language. They do share one author and one language definition."""
import hashlib, os, subprocess, sys, threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "reference"))
sys.setrecursionlimit(1000000)
threading.stack_size(512 * 1024 * 1024)
sha = lambda b: hashlib.sha256(b).hexdigest()
src = open(os.path.join(ROOT, "compiler", "dwc.dw"), "rb").read()
res = {}
def work():
    from dwasm.parser import parse
    from dwasm.check import check
    from dwasm.codegen import compile_program
    res["A"] = compile_program(check(parse(src.decode("latin-1"))))
t = threading.Thread(target=work); t.start(); t.join()
A = res["A"]
path = "/tmp/dwasm-ddc-A.wasm"; open(path, "wb").write(A)
dist = open(os.path.join(ROOT, "dist", "dwc.wasm"), "rb").read()
print("A python compiler        %6d bytes %s" % (len(A), sha(A)))
print("C dist/dwc.wasm          %6d bytes %s" % (len(dist), sha(dist)))
ok = A == dist
for host in ("wasmtime", "node"):
    cmd = ["wasmtime", "run", path] if host == "wasmtime" else ["node", os.path.join(ROOT, "host", "run_stdio.mjs"), path]
    B = subprocess.run(cmd, input=src, capture_output=True, check=True).stdout
    print("B %-9s A compiling it %6d bytes %s" % (host, len(B), sha(B)))
    ok = ok and B == A
seed = open(os.path.join(ROOT, "seed", "dwc-0.5.0.wasm"), "rb").read()
print("seed sha256 == documented checksum: %s" % (sha(seed) == "bcf21b0151a050a3ef02e1c09b5a1db1ab84f21d4dca720f35774a64e87f6337"))
ok = ok and sha(seed) == "bcf21b0151a050a3ef02e1c09b5a1db1ab84f21d4dca720f35774a64e87f6337"
print("A == B == C: %s" % ok)
sys.exit(0 if ok else 1)
