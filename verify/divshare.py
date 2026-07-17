#!/usr/bin/env python3
"""One quotient for a division and a remainder of the same name inside a statement.

`x / 7 + x % 7` used to compute the magic-multiply quotient twice. Since 0.60 the first one leaves it
in the i32 temporary local and the second reads it back, which is sound only while that local still
holds it: a commoned pair, an array index and a power-of-two division all write the same local, so
each of them drops the entry, and so does the start of a statement, because a branch may skip the
store.

Every program is compiled by the compiler in D and by the Python reference and required to be the
same bytes, then run and compared against the arithmetic computed here. The instruction count is
checked too, because a program that is byte identical can still be right by accident:

  share    one statement per divisor, so one i64.mul per divisor
  twin     the same work in two statements, which cannot share, so two i64.mul per divisor
  hazards  a commoned pair, a power-of-two division, a dividend that is not a name and an array
           index all write the temporary between a quotient and its reuse
  plain    a divisor in a local, which no rule reduces and no entry covers

usage: divshare.py
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
WASM = "dist/dwc.wasm"
D = ["wasmtime", "run", WASM]
PY = [sys.executable, os.environ.get("DASM_PY", "tools/pydwc.py")]


def trunc(a, b):
    q = abs(a) // abs(b)
    return q if (a < 0) == (b < 0) else -q


def wrap32(v):
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v >= (1 << 31) else v


DIVS = [3, 7, 11, 13, 100, -17, -1000, 2147483647]

SHARE = """fn main() {
    let x: i32 = -300;
    let acc: i32 = 0;
    while x <= 300 {
%s        x = x + 1;
    }
    print(acc);
    return;
}
"""

SHARE_LINES = "".join("        acc = acc + x / %d + x %% %d;\n" % (d, d) for d in DIVS)
TWIN_LINES = "".join("        acc = acc + x / %d;\n        acc = acc + x %% %d;\n" % (d, d) for d in DIVS)

PRODUCT = """fn main() {
    let x: i32 = -300;
    let acc: i32 = 0;
    while x <= 300 {
%s        x = x + 1;
    }
    print(acc);
    return;
}
"""
PRODUCT_LINES = "".join("        acc = acc + (x / %d) * (x %% %d);\n" % (d, d) for d in DIVS)
REVERSE_LINES = "".join("        acc = acc + x %% %d + x / %d;\n" % (d, d) for d in DIVS)

HAZARDS = """memory 8;
array a: i32[8];
fn main() {
    let x: i32 = -50;
    let acc: i32 = 0;
    while x <= 50 {
        acc = acc + (x / 7 + 1) * (x / 7 + 1) + x % 7;
        acc = acc + (x / 7) / 4 + x % 7;
        acc = acc + (x + 1) / 7 + x % 7;
        a[(x / 13) + 4] = x % 13;
        acc = acc + a[(x / 13) + 4] + x % 13;
        x = x + 1;
    }
    print(acc);
    return;
}
"""

PLAIN = """fn main() {
    let x: i32 = -300;
    let d: i32 = 7;
    let acc: i32 = 0;
    while x <= 300 {
        acc = acc + x / d + x % d;
        x = x + 1;
    }
    print(acc);
    return;
}
"""


def compile_with(cmd, src):
    return subprocess.run(cmd, input=src.encode(), capture_output=True, timeout=300)


def run_module(module):
    open("/tmp/dvs.wasm", "wb").write(module)
    p = subprocess.run(["wasmtime", "run", "/tmp/dvs.wasm"], capture_output=True, timeout=300)
    return p.returncode, p.stdout


def count(module, name):
    open("/tmp/dvs_op.wasm", "wb").write(module)
    out = subprocess.run(["wasm-tools", "print", "/tmp/dvs_op.wasm"], capture_output=True, check=True).stdout.decode()
    return out.count(name)


def loop_expected(step):
    """the same loop the programs run, one accumulator per iteration"""
    acc = 0
    for x in range(-300, 301):
        acc = wrap32(acc + step(x))
    return acc


def hazard_expected():
    acc = 0
    for x in range(-50, 51):
        q7 = trunc(x, 7)
        acc = wrap32(acc + (q7 + 1) * (q7 + 1) + (x - q7 * 7))
        q7 = trunc(x, 7)
        acc = wrap32(acc + trunc(q7, 4) + (x - q7 * 7))
        q1 = trunc(x + 1, 7)
        acc = wrap32(acc + q1 + (x - trunc(x, 7) * 7))
        q13 = trunc(x, 13)
        idx = q13 + 4
        slot = x - q13 * 13
        if not 0 <= idx < 8:
            raise SystemExit("divshare: hazard index %d outside the array" % idx)
        acc = wrap32(acc + slot + (x - q13 * 13))
    return acc


def main():
    bad = 0
    checked = 0
    programs = 0

    def check(name, src, want, muls):
        nonlocal bad, checked, programs
        programs += 1
        a = compile_with(D, src)
        b = compile_with(PY, src)
        if a.returncode != 0 or b.returncode != 0:
            bad += 1
            print("FAIL compile %s: D %r / Python %r" % (name, a.stdout[:200], b.stdout[:200]))
            return None
        if a.stdout != b.stdout:
            bad += 1
            print("FAIL bytes %s: the D compiler and the Python reference disagree (%d vs %d bytes)"
                  % (name, len(a.stdout), len(b.stdout)))
            return None
        rc, out = run_module(a.stdout)
        if rc != 0 or out != ("%d\n" % want).encode():
            bad += 1
            print("FAIL result %s: got %r wanted %d" % (name, out[:120], want))
            return None
        got = count(a.stdout, "i64.mul")
        if got != muls:
            bad += 1
            print("FAIL count %s: %d i64.mul, wanted %d" % (name, got, muls))
            return None
        checked += 1
        return a.stdout

    def share_step(d):
        return lambda x: trunc(x, d) + (x - trunc(x, d) * d)

    # share: one statement per divisor, one quotient per statement
    check("share", SHARE % SHARE_LINES,
          loop_expected(lambda x: sum(share_step(d)(x) for d in DIVS)), len(DIVS))
    # twin: two statements per divisor, so nothing can be shared
    check("twin", SHARE % TWIN_LINES,
          loop_expected(lambda x: sum(share_step(d)(x) for d in DIVS)), 2 * len(DIVS))
    # product: the quotient feeds a multiply, and the remainder multiplies it back out
    check("product", PRODUCT % PRODUCT_LINES,
          loop_expected(lambda x: sum(trunc(x, d) * (x - trunc(x, d) * d) for d in DIVS)), len(DIVS))
    # reverse: the remainder comes first and the division reads what it kept
    check("reverse", PRODUCT % REVERSE_LINES,
          loop_expected(lambda x: sum(share_step(d)(x) for d in DIVS)), len(DIVS))
    # hazards: four writers of the temporary between a quotient and its reuse. The first statement
    # shares all three of its divisions (one multiply); each of the other four pays a second one,
    # because a power-of-two division of a non-name, a dividend that is not a name and an array index
    # each write the temporary, so nine in all.
    check("hazards", HAZARDS, hazard_expected(), 9)
    # plain: a divisor in a local is not a constant, so every division stays a division
    m = check("plain", PLAIN, loop_expected(lambda x: trunc(x, 7) + (x - trunc(x, 7) * 7)), 0)
    if m is not None:
        divs = count(m, "i32.div_s") + count(m, "i32.rem_s")
        if divs != 2:
            bad += 1
            print("FAIL plain: %d signed divisions and remainders, wanted 2" % divs)

    print("divshare: %d programs, %d values checked, %d failures" % (programs, checked, bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
