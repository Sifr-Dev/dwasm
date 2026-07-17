#!/usr/bin/env python3
"""Constant folding check. Random constant expressions (edge values, nested, division by zero, minimum / -1) are compiled twice:
A with the literals inline (folded), B with every literal moved into a local variable (not foldable). The two programs must print
the same text and trap in the same cases, on both compilers, and the D and Python outputs must be byte identical.
usage: fold.py SEED COUNT"""
import os, random, subprocess, sys
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); os.chdir(root)
seed, count = int(sys.argv[1]), int(sys.argv[2]); R = random.Random(seed)
I32 = [0, 1, 2, 3, 7, 31, 32, 100, 65535, 2147483647, -1, -2, -7, -2147483647, "MIN"]
I64 = [0, 1, 2, 5, 4294967296, 9223372036854775807, -1, -3, -4294967297, -9223372036854775807, "MIN"]
class Lit:
    def __init__(s, ty, v): s.ty, s.v = ty, v
def gen(ty, d):
    if d == 0 or R.random() < 0.25:
        return Lit(ty, R.choice(I32 if ty == "i32" else I64))
    r = R.random()
    if r < 0.12: return ("neg", ty, gen(ty, d - 1))
    if ty == "i32" and r < 0.2: return ("not", "i32", gen("i32", d - 1))
    if ty == "i32" and r < 0.4: return ("cmp", R.choice(["==", "!=", "<", ">", "<=", ">="]), gen("i32", d - 1), gen("i32", d - 1))
    if ty == "i32" and r < 0.45: return ("log", R.choice(["&&", "||"]), gen("i32", d - 1), gen("i32", d - 1))
    return ("bin", R.choice("+-*/%"), ty, gen(ty, d - 1), gen(ty, d - 1))
def lit(l):
    v = l.v
    if v == "MIN": return "(-2147483647 - 1)" if l.ty == "i32" else "(-9223372036854775807 - 1)"
    return "(%d)" % v
def render(e, B, decls):
    if isinstance(e, Lit):
        if not B: return lit(e)
        n = "v%d" % len(decls); decls.append("    let %s: %s = %s;\n" % (n, e.ty, lit(e))); return n
    if e[0] == "neg": return "(-%s)" % render(e[2], B, decls)
    if e[0] == "not": return "(!%s)" % render(e[2], B, decls)
    if e[0] == "cmp": return "(%s %s %s)" % (render(e[2], B, decls), e[1], render(e[3], B, decls))
    if e[0] == "log": return "(%s %s %s)" % (render(e[2], B, decls), e[1], render(e[3], B, decls))
    return "(%s %s %s)" % (render(e[3], B, decls), e[1], render(e[4], B, decls))
def prog(e, ty, B):
    decls = []; text = render(e, B, decls)
    return "fn main() {\n" + "".join(decls) + "    let t: %s = %s;\n    print(t);\n}\n" % (ty, text)
def comp(cmd, src): return subprocess.run(cmd, input=src.encode(), capture_output=True)
def run(wasm):
    open("/tmp/fold.wasm", "wb").write(wasm); p = subprocess.run(["wasmtime", "run", "/tmp/fold.wasm"], capture_output=True)
    return (p.returncode != 0, p.stdout)
bad = folded = traps = rejected = 0
for i in range(count):
    ty = R.choice(["i32", "i32", "i64"]); e = gen(ty, R.randint(1, 5))
    A, Bs = prog(e, ty, False), prog(e, ty, True)
    ad, ap = comp(["wasmtime", "run", "dist/dwc.wasm"], A), comp([sys.executable, "tools/pydwc.py"], A)
    bd, bp = comp(["wasmtime", "run", "dist/dwc.wasm"], Bs), comp([sys.executable, "tools/pydwc.py"], Bs)
    if ad.stdout != ap.stdout or bd.stdout != bp.stdout or ad.returncode != ap.returncode or bd.returncode != bp.returncode:
        bad += 1; print("FAIL compilers differ", i); open("/tmp/fold_fail_%d.dw" % i, "w").write(A); continue
    if ad.returncode != 0 or bd.returncode != 0:
        if ad.returncode != bd.returncode: bad += 1; print("FAIL accept differs", i); open("/tmp/fold_fail_%d.dw" % i, "w").write(A)
        else: rejected += 1
        continue
    ra, rb = run(ad.stdout), run(bd.stdout)
    if ra != rb: bad += 1; print("FAIL result differs", i, ra, rb); open("/tmp/fold_fail_%d.dw" % i, "w").write(A); continue
    traps += ra[0]; folded += len(ad.stdout) < len(bd.stdout)
print("fold seed %d: %d programs, %d identical results (%d trap in both, %d rejected by both), %d smaller than the unfolded form, %d failures" % (seed, count, count - rejected - bad, traps, rejected, folded, bad))
sys.exit(1 if bad else 0)
