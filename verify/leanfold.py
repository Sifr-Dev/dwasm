#!/usr/bin/env python3
"""Generated test linking the Lean model to the real compilers. Random constant expressions (the verify/fold.py generator without
&& and ||) are written in a prefix form and sent to lean/Fold.lean's `fold` through lean/Run.lean (lean --run). Then:
  model answers v   -> the program with the literals inline, compiled by D and by Python (bytes identical), must print v;
  model answers none -> the same program must behave like the program with the literals in locals (same output or both trap).
Needs Lean 4.15.0 on PATH. usage: leanfold.py SEED COUNT"""
import os, random, subprocess, sys
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); os.chdir(root)
seed, count = int(sys.argv[1]), int(sys.argv[2]); R = random.Random(seed)
I32 = [0, 1, 2, 3, 7, 31, 100, 65535, 2147483647, -1, -2, -7, -2147483647, "MIN"]
I64 = [0, 1, 2, 5, 4294967296, 9223372036854775807, -1, -3, -4294967297, -9223372036854775807, "MIN"]
NAMES = {"+": "add", "-": "sub", "*": "mul", "/": "div", "%": "rem", "==": "eq", "!=": "ne", "<": "lt", ">": "gt", "<=": "le", ">=": "ge"}
def num(ty, v): return (-2**31 if ty == "i32" else -2**63) if v == "MIN" else v
def gen(ty, d):
    if d == 0 or R.random() < 0.25: return ("lit", ty, R.choice(I32 if ty == "i32" else I64))
    r = R.random()
    if r < 0.12: return ("neg", ty, gen(ty, d - 1))
    if ty == "i32" and r < 0.2: return ("not", ty, gen(ty, d - 1))
    if ty == "i32" and r < 0.45: return ("bin", R.choice(["==", "!=", "<", ">", "<=", ">="]), "i32", gen("i32", d - 1), gen("i32", d - 1))
    return ("bin", R.choice("+-*/%"), ty, gen(ty, d - 1), gen(ty, d - 1))
def toks(e):
    if e[0] == "lit": return "lit %d" % num(e[1], e[2])
    if e[0] in ("neg", "not"): return e[0] + " " + toks(e[2])
    return "bin %s %s %s" % (NAMES[e[1]], toks(e[3]), toks(e[4]))
def text(e, B, decls):
    if e[0] == "lit":
        v = num(e[1], e[2]); lit = "(%d)" % v if v != num(e[1], "MIN") else ("(-2147483647 - 1)" if e[1] == "i32" else "(-9223372036854775807 - 1)")
        if not B: return lit
        n = "v%d" % len(decls); decls.append("    let %s: %s = %s;\n" % (n, e[1], lit)); return n
    if e[0] == "neg": return "(-%s)" % text(e[2], B, decls)
    if e[0] == "not": return "(!%s)" % text(e[2], B, decls)
    return "(%s %s %s)" % (text(e[3], B, decls), e[1], text(e[4], B, decls))
def prog(e, ty, B):
    d = []; t = text(e, B, d); return "fn main() {\n" + "".join(d) + "    let t: %s = %s;\n    print(t);\n}\n" % (ty, t)
cases = []
for i in range(count):
    ty = R.choice(["i32", "i32", "i64"]); cases.append((ty, gen(ty, R.randint(1, 5))))
inp = "".join("%d %s\n" % (32 if ty == "i32" else 64, toks(e)) for ty, e in cases)
cat = open("lean/Fold.lean").read() + open("lean/Run.lean").read(); open("/tmp/LeanFold.lean", "w").write(cat)
lean = subprocess.run(["lean", "--run", "/tmp/LeanFold.lean"], input=inp.encode(), capture_output=True).stdout.decode().split("\n")
lean = [x for x in lean if x == "none" or x == "bad" or x.lstrip("-").isdigit()]
assert len(lean) == count, "lean answered %d of %d" % (len(lean), count)
def comp(cmd, src): return subprocess.run(cmd, input=src.encode(), capture_output=True)
def run(wasm):
    open("/tmp/lf.wasm", "wb").write(wasm); p = subprocess.run(["wasmtime", "run", "/tmp/lf.wasm"], capture_output=True); return (p.returncode != 0, p.stdout.decode().strip())
bad = nsome = nnone = 0
for (ty, e), ans in zip(cases, lean):
    A = prog(e, ty, False); d, p = comp(["wasmtime", "run", "dist/dwc.wasm"], A), comp([sys.executable, "tools/pydwc.py"], A)
    if ans == "bad" or d.stdout != p.stdout or d.returncode or p.returncode: bad += 1; print("FAIL parse or compile", ans); continue
    r = run(d.stdout)
    if ans != "none":
        nsome += 1
        if r != (False, ans): bad += 1; print("FAIL model", ans, "compiler", r); open("/tmp/lf_fail.dw", "w").write(A)
    else:
        nnone += 1
        b = comp(["wasmtime", "run", "dist/dwc.wasm"], prog(e, ty, True))
        if r != run(b.stdout): bad += 1; print("FAIL none case differs"); open("/tmp/lf_fail.dw", "w").write(A)
print("leanfold seed %d: %d expressions, the model folds %d (the compiled program prints that value on D and Python), leaves %d (same behaviour as unfolded), %d failures" % (seed, count, nsome, nnone, bad))
sys.exit(1 if bad else 0)
