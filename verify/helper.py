#!/usr/bin/env python3
"""Bounds helper presence gate (0.27). The abounds helper is emitted only when some array access has a literal index outside its array;
every other access is checked inline or needs no check. Each program here reads and writes arrays (i32 and i64, sizes 1 to 8) at literal
in-range indexes, at a variable index, at an expression index, and in some programs at a literal index outside the array, and some also
touch struct fields. A is compiled by the current compiler, B by the release v0.26.0 compiler, which always carries the helper.
Required: A and B print the same thing and trap together; D and Python bytes are identical; A validates; and the function list read with
wasm-tools (an independent tool, not our code) carries the helper exactly when the program has an out-of-range literal index, while B
always carries it.
usage: helper.py SEED COUNT"""
import os, random, subprocess, sys
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); os.chdir(root)
seed, count = int(sys.argv[1]), int(sys.argv[2]); R = random.Random(seed)
HELPER = ["local.get 0", "local.get 1", "i32.ge_u", "if", "unreachable", "end", "local.get 0"]
def functions(path):
    out = subprocess.run(["wasm-tools", "print", path], capture_output=True, check=True).stdout.decode()
    fns, cur = [], None
    for line in out.splitlines():
        if line.startswith("  (func"):
            cur = []
        elif cur is not None:
            if line == "  )":
                fns.append(cur); cur = None
            else:
                body = line.split(";;")[0].strip()
                if body:
                    cur.append(body)
    return fns
def has_helper(path):
    return any(f == HELPER for f in functions(path))
def compile_with(cmd, src):
    return subprocess.run(cmd, input=src.encode(), capture_output=True)
def run(w):
    open("/tmp/hp.wasm", "wb").write(w)
    p = subprocess.run(["wasmtime", "run", "/tmp/hp.wasm"], capture_output=True)
    return (p.returncode != 0, p.stdout)
def prog(ty, size, ops, use_struct):
    body, oob = "", False
    for kind, idx, val, form in ops:
        if form == "lit":
            text = str(idx)
            # a negative literal is not a literal node: it parses as unary minus, so it takes the
            # inline check through the temporary and needs no helper. Only a non-negative literal
            # at or past the size calls the helper.
            if idx >= size: oob = True
        elif form == "var":
            text = "i"
        else:
            text = "(%s)" % {"add": "i + 0", "mul": "i * 1", "sub": "i - 0"}[form]
        body += ("    a[%s] = %s;\n" % (text, val)) if kind == "w" else ("    print(a[%s]);\n" % text)
    st = "struct P { x: i32, y: i64 }\nstatic p: P;\n" if use_struct else ""
    sf = "    p.x = p.x + 1;\n    p.y = p.y + i64(2);\n    print(p.x);\n    print(p.y);\n" if use_struct else ""
    src = ("memory 2;\narray a: %s[%d];\n%s" % (ty, size, st) +
           "fn main() {\n    let i: i32 = %d;\n%s%s    print(i);\n}\n" % (R.randint(0, size - 1), body, sf))
    return src, oob
open("/tmp/helper_v026.wasm", "wb").write(subprocess.run(["git", "show", "v0.26.0:dist/dwc.wasm"], capture_output=True, check=True).stdout)
fixed = ["memory 2;\narray a: i32[4];\nfn main() {\n    a[0] = 7;\n    a[3] = a[0] + 1;\n    print(a[3]);\n}\n",
         "memory 2;\narray a: i32[4];\nfn main() {\n    a[4] = 7;\n}\n",
         "struct P { x: i32, y: i64 }\nstatic p: P;\nfn main() {\n    p.x = 5;\n    print(p.x);\n}\n"]
bad = n = traps = absent = present = 0
def judge(src, expect, label):
    global bad, n, traps, absent, present
    ad = compile_with(["wasmtime", "run", "dist/dwc.wasm"], src)
    ap = compile_with([sys.executable, "tools/pydwc.py"], src)
    bd = compile_with(["wasmtime", "run", "/tmp/helper_v026.wasm"], src)
    if ad.returncode or bd.returncode or ad.stdout != ap.stdout:
        bad += 1; print("FAIL compile", label, ad.stdout[:90]); return
    open("/tmp/hp_new.wasm", "wb").write(ad.stdout); open("/tmp/hp_old.wasm", "wb").write(bd.stdout)
    v = subprocess.run(["wasm-tools", "validate", "/tmp/hp_new.wasm"], capture_output=True)
    if v.returncode:
        bad += 1; print("FAIL validate", label, v.stderr[:90]); return
    got, old = has_helper("/tmp/hp_new.wasm"), has_helper("/tmp/hp_old.wasm")
    if got != expect or not old:
        bad += 1; print("FAIL helper %s: new %s expected %s, v0.26.0 %s" % (label, got, expect, old)); return
    ra, rb = run(ad.stdout), run(bd.stdout)
    if ra != rb:
        bad += 1; print("FAIL behaviour", label, ra, rb); return
    n += 1; traps += ra[0]; present += got; absent += not got
for i, src in enumerate(fixed):
    judge(src, i == 1, "fixed%d" % i)
for _ in range(count):
    ty = R.choice(["i32", "i64"]); size = R.randint(1, 8)
    oob = R.choice([0, 0, 0, 0.1])
    ops = []
    for _ in range(R.randint(1, 8)):
        form = R.choice(["lit", "lit", "var", "add", "mul", "sub"])
        idx = R.choice([size, size + 1, -1, 0]) if R.random() < oob else R.randint(0, size - 1)
        ops.append((R.choice("wrr"), idx, R.randint(-5, 99), form))
    src, want = prog(ty, size, ops, R.random() < 0.3)
    judge(src, want, "gen")
print("helper seed %d: %d programs, helper present in %d and absent in %d, %d trap, %d failures"
      % (seed, n, present, absent, traps, bad)); sys.exit(1 if bad else 0)
