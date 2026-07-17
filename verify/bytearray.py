#!/usr/bin/env python3
"""i8 and u8 array gate (0.66). A byte array stores one byte an element, an index scales by one byte, a u8 element reads
unsigned and an i8 element reads signed, both as i32, and an index past the end still traps. Every program is compiled by
the D compiler and the Python reference, the two modules must be byte identical, and the run output and the trap or
no-trap must match. usage: bytearray.py"""
import os, subprocess, sys
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); os.chdir(root)
def comp(cmd, src): return subprocess.run(cmd, input=src.encode(), capture_output=True)
def run(w, tag):
    p = "/tmp/f64a_%s.wasm" % tag; open(p, "wb").write(w)
    r = subprocess.run(["wasmtime", "run", p], capture_output=True); return (r.returncode != 0, r.stdout)
P = [("memory 2;\narray u: u8[4];\nfn main() {\n    u[0] = 200;\n    u[1] = 7;\n    print(u[0]);\n    print(u[0] + u[1]);\n}\n", "u8 zero extends"),
     ("memory 2;\narray s: i8[4];\nfn main() {\n    s[0] = 200;\n    s[1] = -5;\n    print(s[0]);\n    print(s[0] + s[1]);\n}\n", "i8 sign extends"),
     ("memory 2;\narray u: u8[8];\nfn main() {\n    let i: i32 = 3;\n    u[i] = 250;\n    u[i + 1] = 10;\n    print(u[i]);\n    print(u[i + 1]);\n}\n", "variable index scales one byte"),
     ("memory 2;\narray u: u8[4];\narray s: i8[4];\nfn main() {\n    u[0] = 200;\n    s[0] = 200;\n    u[1] = 7;\n    print(u[1]);\n    print(s[0]);\n}\n", "byte arrays do not overlap"),
     ("memory 2;\narray u: u8[3];\nfn main() {\n    let i: i32 = 3;\n    u[i] = 1;\n    print(1);\n}\n", "index past the end traps"),
     ("memory 2;\narray b: u8[6];\narray w: i32[2];\nfn main() {\n    b[0] = 240;\n    b[5] = 245;\n    print(b[0]);\n    print(b[5]);\n    w[0] = b[5];\n    print(w[0]);\n}\n", "byte array next to an i32 array"),
     # 0.66: the pointer walk (0.44) steps by the element size. It was a hardcoded four bytes, so a byte loop
     # stored at every fourth address and read back zeros; these two cases are what caught it.
     ("memory 2;\narray b: u8[6];\narray w: i32[2];\nfn main() {\n    let k: i32 = 0;\n    while k < 6 {\n        b[k] = k + 240;\n        k = k + 1;\n    }\n    print(b[0]);\n    print(b[5]);\n    w[0] = b[1];\n    print(w[0]);\n}\n", "pointer walk over u8 steps one byte"),
     ("memory 2;\narray s: i8[5];\nfn main() {\n    let k: i32 = 0;\n    while k < 5 {\n        s[k] = 120 + k;\n        k = k + 1;\n    }\n    let j: i32 = 0;\n    while j < 5 {\n        print(s[j]);\n        j = j + 1;\n    }\n}\n", "pointer walk over i8 reads back signed")]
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
    print("ok %-32s trap=%-5s output=%r" % (name, rd[0], rd[1]))
print("bytearray: %d programs, D and Python bytes identical, wasm-tools validate clean, %d failures" % (len(P), bad))
sys.exit(1 if bad else 0)
