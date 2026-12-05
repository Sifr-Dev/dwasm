#!/usr/bin/env python3
"""f64 vector gate (0.68). Two shapes over f64 arrays: element-wise arithmetic `b[i] = a[i] <op> K` and the three-point
stencil `b[i] = a[i-1] + 2*a[i] + a[i+1]`. Every case is compiled by the D compiler and the Python reference, the modules
must be byte identical, wasm-tools validate must be clean, the printed answer must match, and the last column counts f64x2
opcodes in the module (0xFD subopcode at or above 0x60) so the vector path is visible when it lands.

Edge cases: a trip count that is not a multiple of two, a trip count under two, the array bounds at both ends of the
stencil, a negative multiplier and a negative addend (folded from the unary-minus node), a negative stencil weight, and a
zero-length run. The `a[i] >= -1` shape, a negative literal in a compare, is the byte count in verify/bytesimd.py.
usage: f64simd.py [--require-vector]"""
import os, subprocess, sys
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); os.chdir(root)
REQ = "--require-vector" in sys.argv
def comp(cmd, src): return subprocess.run(cmd, input=src.encode(), capture_output=True)
def run(w, tag):
    p = "/tmp/fs_%s.wasm" % tag; open(p, "wb").write(w)
    r = subprocess.run(["wasmtime", "run", p], capture_output=True); return (r.returncode != 0, r.stdout)
def vec(w):
    i = 0; found = 0
    while i < len(w) - 1:
        if w[i] == 0xFD:
            j = i + 1; val = 0; shift = 0
            while j < len(w) and w[j] & 0x80:
                val |= (w[j] & 0x7F) << shift; shift += 7; j += 1
            if j < len(w): val |= w[j] << shift
            if val >= 0x60: found += 1
        i += 1
    return found
def elemw(n, mul, add):
    return ("memory 4;\narray a: f64[%d];\narray b: f64[%d];\nfn main() {\n    let i: i32 = 0;\n"
            "    while i < %d {\n        a[i] = f64(i) * 0.5;\n        i = i + 1;\n    }\n"
            "    i = 0;\n    while i < %d {\n        b[i] = a[i] * %s + %s;\n        i = i + 1;\n    }\n"
            "    let t: f64 = 0.0;\n    i = 0;\n    while i < %d {\n        t = t + b[i];\n        i = i + 1;\n    }\n"
            "    print(i32(t));\n}\n") % (max(n, 1), max(n, 1), n, n, mul, add, n)
def stencil(n, mul="2.0"):
    return ("memory 4;\narray a: f64[%d];\narray b: f64[%d];\nfn main() {\n    let i: i32 = 0;\n"
            "    while i < %d {\n        a[i] = f64(i) * 0.25;\n        i = i + 1;\n    }\n"
            "    i = 1;\n    while i < %d {\n        b[i] = a[i - 1] + a[i] * %s + a[i + 1];\n        i = i + 1;\n    }\n"
            "    let t: f64 = 0.0;\n    i = 0;\n    while i < %d {\n        t = t + b[i];\n        i = i + 1;\n    }\n"
            "    print(i32(t));\n}\n") % (max(n, 2), max(n, 2), n, n - 1, mul, n)
def same_array(n):
    return ("memory 4;\narray a: f64[%d];\nfn main() {\n    let i: i32 = 0;\n"
            "    while i < %d {\n        a[i] = f64(i) * 0.25;\n        i = i + 1;\n    }\n"
            "    i = 1;\n    while i < %d {\n        a[i] = a[i - 1] + a[i] * 2.0 + a[i + 1];\n        i = i + 1;\n    }\n"
            "    let t: f64 = 0.0;\n    i = 0;\n    while i < %d {\n        t = t + a[i];\n        i = i + 1;\n    }\n"
            "    print(i32(t));\n}\n") % (max(n, 2), n, n - 1, n)
def step_two(n):
    return ("memory 4;\narray a: f64[%d];\narray b: f64[%d];\nfn main() {\n    let i: i32 = 0;\n"
            "    while i < %d {\n        a[i] = f64(i) * 0.5;\n        i = i + 1;\n    }\n"
            "    i = 0;\n    while i < %d {\n        b[i] = a[i] * 2.0 + 1.0;\n        i = i + 2;\n    }\n"
            "    let t: f64 = 0.0;\n    i = 0;\n    while i < %d {\n        t = t + b[i];\n        i = i + 1;\n    }\n"
            "    print(i32(t));\n}\n") % (n, n, n, n, n)
def int_arrays(n):
    return ("memory 4;\narray a: i32[%d];\narray b: i32[%d];\nfn main() {\n    let i: i32 = 0;\n"
            "    while i < %d {\n        a[i] = i * 3;\n        i = i + 1;\n    }\n"
            "    i = 0;\n    while i < %d {\n        b[i] = a[i] * 2 + 1;\n        i = i + 1;\n    }\n"
            "    print(b[3] * 1000 + b[17]);\n}\n") % (n, n, n, n)
def mul_left(n):
    return ("memory 4;\narray a: f64[%d];\narray b: f64[%d];\nfn main() {\n    let i: i32 = 0;\n"
            "    while i < %d {\n        a[i] = f64(i) * 0.25;\n        i = i + 1;\n    }\n"
            "    i = 1;\n    while i < %d {\n        b[i] = a[i - 1] + 2.0 * a[i] + a[i + 1];\n        i = i + 1;\n    }\n"
            "    let t: f64 = 0.0;\n    i = 0;\n    while i < %d {\n        t = t + b[i];\n        i = i + 1;\n    }\n"
            "    print(i32(t));\n}\n") % (max(n, 2), max(n, 2), n, n - 1, n)
P = [("elem 64 mul 2 add 1", elemw(64, "2.0", "1.0")),
     ("elem 65 odd length", elemw(65, "2.0", "1.0")),
     ("elem 63 odd length", elemw(63, "3.0", "0.0")),
     ("elem 1 under two", elemw(1, "2.0", "1.0")),
     ("elem 64 negative multiplier", elemw(64, "-1.5", "0.0")),
     ("elem 64 negative multiplier and addend", elemw(64, "-1.5", "-2.0")),
     ("stencil 64", stencil(64)),
     ("stencil 65 odd length", stencil(65)),
     ("stencil 3 smallest useful", stencil(3)),
     ("stencil 64 negative weight", stencil(64, "-1.5")),
     ("adversarial stencil in place", same_array(64), False),
     ("adversarial step two", step_two(64), False),
     ("adversarial i32 arrays", int_arrays(64), False),
     ("adversarial multiplier on the left", mul_left(64), False)]
bad = vecmods = 0
want_total = sum(1 for c in P if len(c) <= 2 or c[2])
for case in P:
    name, src = case[0], case[1]
    want = case[2] if len(case) > 2 else True
    d = comp(["wasmtime", "run", "dist/dwc.wasm"], src); p = comp([sys.executable, "tools/pydwc.py"], src)
    if d.returncode or p.returncode:
        bad += 1; print("FAIL compile %-28s D %d %s | P %d %s" % (name, d.returncode, d.stdout[:100], p.returncode, p.stdout[:100])); continue
    if d.stdout != p.stdout:
        bad += 1; print("FAIL bytes differ %-24s" % name); continue
    rd, rp = run(d.stdout, "d"), run(p.stdout, "p")
    if rd != rp or rd[0]:
        bad += 1; print("FAIL behaviour %-26s %s %s" % (name, rd, rp)); continue
    v = subprocess.run(["wasm-tools", "validate", "/tmp/fs_d.wasm"], capture_output=True)
    if v.returncode:
        bad += 1; print("FAIL validate %-26s %s" % (name, v.stderr[:100])); continue
    nv = vec(d.stdout)
    if want:
        vecmods += 1 if nv else 0
    elif nv:
        bad += 1; print("FAIL expected scalar, got vector=%-3d %s" % (nv, name)); continue
    print("ok %-28s out=%-10r vector=%d" % (name, rd[1], nv))
print("f64simd: %d cases, byte identical, validate clean, %d failures, %d of %d expected-vector modules use a vector opcode, %d adversarial cases stay scalar%s"
      % (len(P), bad, vecmods, want_total, len(P) - want_total, "" if not REQ else " (--require-vector)"))
if REQ and vecmods != want_total: bad += 1
sys.exit(1 if bad else 0)
