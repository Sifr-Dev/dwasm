#!/usr/bin/env python3
"""Strength reduction gate (x / 2^k, x % 2^k, signed, by shifts). Each program computes one division or one remainder, and the
dividend is written five ways: a variable, a sum (x + 3), a product (x * 5), a call h(x) and an array element a[i]. Every case is
compiled twice: with the divisor as a literal, which the rule may reduce, and with the divisor in a local, which it never can.
Required: the same output from both forms, D and Python bytes identical, and, read from `wasm-tools print`, no signed division or
remainder in the literal form when the divisor is 2 or more (against exactly one in the local form), and exactly one in both when
the divisor is 1, which is the dividend itself. 0.59 extends the reduction to every constant i32 divisor: a power of two becomes a
shift, anything else the magic multiply. An i64 division is still a division, so its literal form keeps one. The assertion about the local form is what makes this gate able to see a reduction that
only fires for variables: without it, a program with an expression dividend compares two unreduced forms and passes whatever the
compiler does.
usage: strength.py SEED COUNT"""
import os, random, subprocess, sys
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); os.chdir(root)
seed, count = int(sys.argv[1]), int(sys.argv[2]); R = random.Random(seed)
XS = {"i32": [0, 1, -1, 2, -2, 3, -3, 7, -7, 8, -8, 100, -100, 2147483647, -2147483647, "MIN", 65535, -65536],
      "i64": [0, 1, -1, 2, -2, 3, -3, 7, -7, 1023, -1023, 4294967296, -4294967297, 9223372036854775807,
              -9223372036854775807, "MIN"]}
FORMS = ["var", "sum", "mul", "call", "arr"]
DIVS = {"i32": "i32.div_s", "i64": "i64.div_s"}
REMS = {"i32": "i32.rem_s", "i64": "i64.rem_s"}
def lit(ty, v):
    if v == "MIN":
        return "(-2147483647 - 1)" if ty == "i32" else "(-9223372036854775807 - 1)"
    return "(%d)" % v
def prog(ty, x, d, op, form, local_divisor):
    div = {"var": "x", "sum": "(x + 3)", "mul": "(x * 5)", "call": "h(x)", "arr": "a[i]"}[form]
    decls = "    let d: %s = %d;\n" % (ty, d) if local_divisor else ""
    dv = "d" if local_divisor else "(%d)" % d
    val = "7" if ty == "i32" else "i64(7)"
    return ("memory 2;\narray a: %s[8];\nfn h(v: %s) -> %s { return v + 1; }\n" % (ty, ty, ty) +
            "fn main() {\n    let x: %s = %s;\n    let i: i32 = 3;\n    a[3] = %s;\n%s    print(%s %s %s);\n}\n"
            % (ty, lit(ty, x), val, decls, div, op, dv))
def comp(cmd, src): return subprocess.run(cmd, input=src.encode(), capture_output=True)
def run(w):
    open("/tmp/st.wasm", "wb").write(w)
    p = subprocess.run(["wasmtime", "run", "/tmp/st.wasm"], capture_output=True); return (p.returncode != 0, p.stdout)
def count_op(w, name):
    open("/tmp/st_op.wasm", "wb").write(w)
    out = subprocess.run(["wasm-tools", "print", "/tmp/st_op.wasm"], capture_output=True, check=True).stdout.decode()
    return out.count(name)
bad = n = fired = 0
for _ in range(count):
    ty = R.choice(["i32", "i64"]); x = R.choice(XS[ty]); op = R.choice(["/", "%"]); form = R.choice(FORMS)
    top = 31 if ty == "i32" else 63
    power = R.random() < 0.7
    d = 2 ** R.randint(1, top - 2) if power else R.choice([1, 3, 5, 6, 1000, 2 ** (top - 1) - 1, 2 ** (top - 1) + 1])
    A, B = prog(ty, x, d, op, form, False), prog(ty, x, d, op, form, True)
    ad, ap, bd = comp(["wasmtime", "run", "dist/dwc.wasm"], A), comp([sys.executable, "tools/pydwc.py"], A), comp(["wasmtime", "run", "dist/dwc.wasm"], B)
    if ad.returncode or bd.returncode or ad.stdout != ap.stdout:
        bad += 1; print("FAIL compile", form, op, d, ad.stdout[:80], bd.stdout[:80]); open("/tmp/st_fail.dw", "w").write(A); continue
    if run(ad.stdout) != run(bd.stdout):
        bad += 1; print("FAIL result differs", ty, x, form, op, d); open("/tmp/st_fail.dw", "w").write(A); continue
    name = DIVS[ty] if op == "/" else REMS[ty]
    # 0.59: every constant i32 divisor from 2 up is reduced, by a shift or by the magic multiply; an i64
    # divisor is reduced only when it is a power of two
    want = 0 if power or (ty == "i32" and abs(d) >= 2) else 1
    got, base = count_op(ad.stdout, name), count_op(bd.stdout, name)
    if got != want or base != 1:
        bad += 1
        print("FAIL reduction %s %s %s^%d: %d signed %s in the literal form (wanted %d), %d in the local form"
              % (form, op, ty, d, got, name, want, base))
        open("/tmp/st_fail.dw", "w").write(A); continue
    n += 1; fired += got == 0
print("strength seed %d: %d programs, %d reduced by a literal divisor (dividend: variable, sum, product, call, array element), "
      "same result as the unreduced form, D and Python bytes identical, %d failures" % (seed, n, fired, bad))
sys.exit(1 if bad else 0)
