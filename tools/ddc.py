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
old = subprocess.run(["git", "-C", ROOT, "show", "v0.5.0-rust:selfhost/dwc.dw"], capture_output=True, check=True).stdout
def work():
    from dwasm.parser import parse
    from dwasm.check import check
    from dwasm.codegen import compile_program
    res["A"] = compile_program(check(parse(src.decode("latin-1"))))
    # the 0.5.0 seed predates every optimisation, so that one compile turns them off by argument
    res["old"] = compile_program(check(parse(old.decode("latin-1"))), fold=False)
    # and the current source again, with the default, to show the seed mode did not leak
    res["after"] = compile_program(check(parse(src.decode("latin-1"))))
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
print("python compiler on the 0.5.0 source, folding off, == seed (built by Rust): %s" % (res["old"] == seed))
ok = ok and res["old"] == seed
print("a compile after the seed mode is unaffected by it: %s" % (res["after"] == A))
ok = ok and res["after"] == A
print("A == B == C: %s" % ok)
sys.exit(0 if ok else 1)
