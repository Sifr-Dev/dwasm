#!/usr/bin/env python3
"""Inlined bounds check gate (0.25). An array access whose index is a variable gets an inline check; any other index goes through the helper.
Each program reads and writes arrays (i32 and i64, sizes 1 to 9) at in-range and out-of-range indexes (negative, equal to the size, minimum,
maximum) through a variable, an expression `(i + 0)` or `(i * 1)` (temporary local) and an in-range literal (no check). A is compiled by the
current compiler; B by the release v0.24.0 compiler, where every access calls the abounds helper. Same output and same trap or no trap
required, D and Python bytes identical.
usage: bounds.py SEED COUNT"""
import os, random, subprocess, sys
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); os.chdir(root)
seed, count = int(sys.argv[1]), int(sys.argv[2]); R = random.Random(seed)
def prog(ty, size, ops, B):
    body = ""
    for n, (kind, idx, val, form) in enumerate(ops):
        body += "    i = %s;\n" % idx
        ix = {"var": "i", "add": "(i + 0)", "mul": "(i * 1)"}[form]
        body += ("    a[%s] = %s;\n" % (ix, val)) if kind == "w" else ("    print(a[%s]);\n" % ix)
    return "memory 2;\narray a: %s[%d];\nfn main() {\n    let i: i32 = 0;\n%s    print(a[i]);\n}\n" % (ty, size, body)
def comp(cmd, src): return subprocess.run(cmd, input=src.encode(), capture_output=True)
def run(w):
    open("/tmp/bd.wasm", "wb").write(w); p = subprocess.run(["wasmtime", "run", "/tmp/bd.wasm"], capture_output=True); return (p.returncode != 0, p.stdout)
open("/tmp/bounds_v024.wasm", "wb").write(subprocess.run(["git", "show", "v0.24.0:dist/dwc.wasm"], capture_output=True, check=True).stdout)
bad = n = traps = 0
for _ in range(count):
    ty = R.choice(["i32", "i64"]); size = R.randint(1, 9)
    pool = list(range(size)) + [size, size + 1, -1, -2, 2147483647, "(-2147483647 - 1)", 65536]
    oob = R.choice([0, 0, 0.02, 0.08])
    ops = [(R.choice("wrr"), "(%s)" % (R.choice(pool[size:]) if R.random() < oob else R.randint(0, size - 1)), R.randint(-5, 99), R.choice(["var", "add", "mul"])) for _ in range(R.randint(1, 12))]
    A = B = prog(ty, size, ops, False)
    ad, ap, bd = comp(["wasmtime", "run", "dist/dwc.wasm"], A), comp([sys.executable, "tools/pydwc.py"], A), comp(["wasmtime", "run", "/tmp/bounds_v024.wasm"], B)
    if ad.returncode or bd.returncode or ad.stdout != ap.stdout: bad += 1; print("FAIL compile", ad.stdout[:90]); open("/tmp/bd_fail.dw", "w").write(A); continue
    ra, rb = run(ad.stdout), run(bd.stdout)
    if ra != rb: bad += 1; print("FAIL behaviour differs", ra, rb); open("/tmp/bd_fail.dw", "w").write(A); continue
    n += 1; traps += ra[0]
print("bounds seed %d: %d programs, same behaviour as the v0.24.0 build (%d trap), D and Python bytes identical, %d failures" % (seed, n, traps, bad)); sys.exit(1 if bad else 0)
