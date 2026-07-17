#!/usr/bin/env python3
"""Identity rewrites check (x+0, 0+x, x-0, x*1, 1*x, x/1). Random expressions over two variables and the literals 0, 1, 2, -1 are
compiled with the literals inline (rewritten) and with each literal moved into a local (not rewritable). Both forms are run for several
values of the variables, including the edge values; output and trap must match, and D and Python bytes must be identical.
usage: ident.py SEED COUNT"""
import os, random, subprocess, sys
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); os.chdir(root)
seed, count = int(sys.argv[1]), int(sys.argv[2]); R = random.Random(seed)
VALS = {"i32": [0, 1, -1, 7, 2147483647, "MIN"], "i64": [0, 1, -1, 5, 9223372036854775807, "MIN"]}
def val(ty, v):
    return ("(-2147483647 - 1)" if ty == "i32" else "(-9223372036854775807 - 1)") if v == "MIN" else "(%d)" % v
def gen(ty, d):
    if d == 0 or R.random() < 0.3:
        return ("var", R.choice("xy")) if R.random() < 0.55 else ("lit", R.choice([0, 1, 1, 0, 2, -1]))
    return ("bin", R.choice("+-*/%"), gen(ty, d - 1), gen(ty, d - 1))
def render(e, B, decls, ty):
    if e[0] == "var": return e[1]
    if e[0] == "lit":
        if not B: return "(%d)" % e[1]
        n = "k%d" % len(decls); decls.append("    let %s: %s = %d;\n" % (n, ty, e[1])); return n
    return "(%s %s %s)" % (render(e[2], B, decls, ty), e[1], render(e[3], B, decls, ty))
def prog(e, ty, xs, ys, B):
    decls = []; t = render(e, B, decls, ty)
    return "fn f(x: %s, y: %s) -> %s {\n%s    return %s;\n}\nfn main() {\n    print(f(%s, %s));\n}\n" % (ty, ty, ty, "".join(decls), t, val(ty, xs), val(ty, ys))
def comp(cmd, src): return subprocess.run(cmd, input=src.encode(), capture_output=True)
def run(wasm):
    open("/tmp/ident.wasm", "wb").write(wasm); p = subprocess.run(["wasmtime", "run", "/tmp/ident.wasm"], capture_output=True); return (p.returncode != 0, p.stdout)
open("/tmp/ident_old.wasm", "wb").write(subprocess.run(["git", "show", "v0.22.0:dist/dwc.wasm"], capture_output=True, check=True).stdout)
bad = n = smaller = traps = 0
for i in range(count):
    ty = R.choice(["i32", "i64"]); e = gen(ty, R.randint(1, 5))
    for xs, ys in [(R.choice(VALS[ty]), R.choice(VALS[ty])) for _ in range(3)]:
        A, Bs = prog(e, ty, xs, ys, False), prog(e, ty, xs, ys, True)
        ad, ap = comp(["wasmtime", "run", "dist/dwc.wasm"], A), comp([sys.executable, "tools/pydwc.py"], A)
        bd = comp(["wasmtime", "run", "dist/dwc.wasm"], Bs)
        od = comp(["wasmtime", "run", "/tmp/ident_old.wasm"], A)
        if ad.stdout != ap.stdout or ad.returncode != ap.returncode:
            bad += 1; print("FAIL compilers differ"); open("/tmp/ident_fail_%d.dw" % i, "w").write(A); continue
        if ad.returncode or bd.returncode:
            if ad.returncode != bd.returncode: bad += 1; print("FAIL accept differs"); open("/tmp/ident_fail_%d.dw" % i, "w").write(A)
            continue
        ra, rb = run(ad.stdout), run(bd.stdout)
        if ra != rb: bad += 1; print("FAIL result differs", ra, rb); open("/tmp/ident_fail_%d.dw" % i, "w").write(A); continue
        n += 1; traps += ra[0]; smaller += len(ad.stdout) < len(od.stdout)
print("ident seed %d: %d programs run, identical in both forms (%d trap in both), %d smaller than the same program compiled by v0.22.0, %d failures" % (seed, n, traps, smaller, bad))
sys.exit(1 if bad else 0)
