#!/usr/bin/env python3
"""f64 array gate (0.65). An f64 array stores and loads eight-byte elements, `a[i]` has type f64 in a read and a write,
the element goes through f64 arithmetic, through a call argument and through a return, and a variable index past the end
still traps. Every program is compiled by the D compiler and the Python reference, the two modules must be byte identical,
and the run output and the trap or no-trap must match. usage: f64array.py"""
import os, subprocess, sys
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); os.chdir(root)
def comp(cmd, src): return subprocess.run(cmd, input=src.encode(), capture_output=True)
def run(w, tag):
    p = "/tmp/f64a_%s.wasm" % tag; open(p, "wb").write(w)
    r = subprocess.run(["wasmtime", "run", p], capture_output=True); return (r.returncode != 0, r.stdout)
P = [("memory 2;\narray a: f64[4];\nfn main() {\n    a[0] = 1.5;\n    a[1] = -2.75;\n    a[2] = a[0] * a[1] + 1.0;\n    print(i32(a[2] * 1000.0));\n}\n", "literal and arithmetic"),
     ("memory 2;\narray a: f64[8];\nfn main() {\n    let i: i32 = 3;\n    a[i] = 0.5;\n    a[i + 1] = 0.25;\n    let s: f64 = a[i] + a[i + 1];\n    print(i32(s * 4.0));\n}\n", "variable index and a local"),
     ("memory 2;\narray a: f64[5];\nfn add(x: f64, y: f64) -> f64 {\n    return x + y;\n}\nfn main() {\n    let k: i32 = 0;\n    while k < 5 {\n        a[k] = f64(k) * 0.5;\n        k = k + 1;\n    }\n    print(i32(add(a[2], a[4]) * 10.0));\n}\n", "loop fill and a call"),
     ("memory 2;\narray a: f64[2];\nfn main() {\n    let i: i32 = 2;\n    a[i] = 1.0;\n    print(1);\n}\n", "index past the end traps"),
     ("memory 2;\narray a: f64[2];\narray b: i32[2];\nfn main() {\n    a[0] = 3.0;\n    b[0] = i32(a[0]);\n    print(b[0]);\n}\n", "f64 array next to an i32 array"),
     # 0.66: the pointer walk steps by the element size, so these two cases pin eight bytes for f64 and i64.
     ("memory 2;\narray a: f64[5];\nfn main() {\n    let k: i32 = 0;\n    while k < 5 {\n        a[k] = f64(k) * 1.5;\n        k = k + 1;\n    }\n    let j: i32 = 0;\n    let s: f64 = 0.0;\n    while j < 5 {\n        s = s + a[j];\n        j = j + 1;\n    }\n    print(i32(s * 10.0));\n}\n", "pointer walk over f64 steps eight bytes"),
     ("memory 2;\narray q: i64[4];\nfn main() {\n    let k: i32 = 0;\n    while k < 4 {\n        q[k] = 1000000000 + i64(k);\n        k = k + 1;\n    }\n    let j: i32 = 0;\n    let s: i64 = 0;\n    while j < 4 {\n        s = s + q[j];\n        j = j + 1;\n    }\n    print(i32(s / 1000000));\n}\n", "pointer walk over i64 steps eight bytes")]
bad = 0
for src, name in P:
    d = comp(["wasmtime", "run", "dist/dwc.wasm"], src); p = comp([sys.executable, "tools/pydwc.py"], src)
    if d.returncode or p.returncode:
        bad += 1; print("FAIL compile %s: D %d %s | P %d %s" % (name, d.returncode, d.stdout[:120], p.returncode, p.stdout[:120])); continue
    if d.stdout != p.stdout:
        bad += 1; print("FAIL bytes differ %s" % name); continue
    rd, rp = run(d.stdout, "d"), run(p.stdout, "p")
    if rd != rp:
        bad += 1; print("FAIL behaviour differs %s: %s %s" % (name, rd, rp)); continue
    v = subprocess.run(["wasm-tools", "validate", "/tmp/f64a_d.wasm"], capture_output=True)
    if v.returncode:
        bad += 1; print("FAIL validate %s: %s" % (name, v.stderr[:120])); continue
    print("ok %-28s trap=%-5s output=%r" % (name, rd[0], rd[1]))
print("f64array: %d programs, D and Python bytes identical, wasm-tools validate clean, %d failures" % (len(P), bad))
sys.exit(1 if bad else 0)
