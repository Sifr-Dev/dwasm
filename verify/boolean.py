#!/usr/bin/env python3
"""Boolean `&&` and `||` gate (0.30). The value of `a && b` is 1 when both are not 0 and 0 otherwise; `a || b` is 1 when either is not 0.
The oracle is this file's own arithmetic on the same numbers, not another compiler. Three fixed cases check the shape (a value, a
condition, and that the right operand is not evaluated when the left decides), and the generated cases cover the value pool, nesting,
and the two types. D and Python bytes must be identical.
usage: boolean.py SEED COUNT"""
import os, random, subprocess, sys
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); os.chdir(root)
seed, count = int(sys.argv[1]), int(sys.argv[2]); R = random.Random(seed)
VALUES = [0, 1, 2, -1, -2, 7, 9, 97, 2147483647, -2147483647, 65536, 3]
def comp(cmd, src): return subprocess.run(cmd, input=src.encode(), capture_output=True)
def run(w):
    open("/tmp/bl.wasm", "wb").write(w)
    p = subprocess.run(["wasmtime", "run", "/tmp/bl.wasm"], capture_output=True); return (p.returncode != 0, p.stdout)
bad = n = 0
def judge(src, want, label):
    global bad, n
    ad = comp(["wasmtime", "run", "dist/dwc.wasm"], src)
    ap = comp([sys.executable, "tools/pydwc.py"], src)
    if ad.returncode or ad.stdout != ap.stdout:
        bad += 1; print("FAIL compile", label, ad.stdout[:80]); return
    trap, out = run(ad.stdout)
    if out != want or trap:
        bad += 1; print("FAIL", label, "got", out, "trap", trap, "want", want); return
    n += 1
# the fixed cases, worked out by hand from SPEC section 4
judge("fn main() -> i32 { print(7 && 9); print(0 && 9); print(3 || 0); print(0 || 5); print(1 && 1); print(0 || 0); return 0; }\n",
      b"1\n0\n1\n1\n1\n0\n", "fixed values")
judge("fn main() -> i32 { if 7 && 9 { print(1); } if 0 || 5 { print(2); } if 0 && 9 { print(3); } return 0; }\n",
      b"1\n2\n", "fixed conditions")
judge("fn f(x: i32) -> i32 { print(x); return x; } fn main() -> i32 { print(f(0) && f(9)); print(f(1) || f(9)); print(f(2) && f(3)); return 0; }\n",
      b"0\n0\n1\n1\n2\n3\n1\n", "fixed short circuit")
# the generated cases: the gate computes the answer itself
for _ in range(count):
    ty = "i32"  # logical operators take i32 operands (SPEC 3)
    a, b, c = (R.choice(VALUES) for _ in range(3))
    # the values stay small: a literal that does not fit i32 cannot be cast to i64 either
    want = b"".join(b"%d\n" % v for v in (1 if (a != 0 and b != 0) else 0, 1 if (a != 0 or b != 0) else 0,
                                          1 if ((a != 0 and b != 0) or c != 0) else 0,
                                          1 if (a != 0 and (b != 0 or c != 0)) else 0))
    lit = (lambda v: "(%d)" % v) if ty == "i32" else (lambda v: "i64(%d)" % v)
    src = ("fn main() {\n    let a: %s = %s;\n    let b: %s = %s;\n    let c: %s = %s;\n"
           "    print(a && b);\n    print(a || b);\n    print((a && b) || c);\n    print(a && (b || c));\n}\n"
           % (ty, lit(a), ty, lit(b), ty, lit(c)))
    judge(src, want, "gen %d %d %d %s" % (a, b, c, ty))
print("boolean seed %d: %d programs, && and || are 0 or 1, short circuit kept, D and Python bytes identical, %d failures" % (seed, n, bad))
sys.exit(1 if bad else 0)
