#!/usr/bin/env python3
"""Division and remainder by a constant that is not a power of two: the magic multiply.

`x / d` for a constant d that is not a power of two is a multiply by a magic number, a shift and a
correction for a negative dividend, instead of i32.div_s, which an engine may lower to a call into a
helper. `x % d` is `x - (x / d) * d` on top of that. The magic number and the shift are Hacker's
Delight's magic.c for a positive divisor, and a negative divisor is the positive one with the
quotient negated.

Three programs, each compiled by the compiler in D and by the Python reference and required to be the
same bytes:

  small   every divisor against every dividend from -300 to 300, as a name
  forms   the boundary dividends, as a name, a sum and a product
  nonneg  a dividend the intervals prove cannot be negative, so the correction is left out

A call as the dividend is left out on purpose: `h(a[i])` is a shape where the compiler in D elides the
bounds check on the array read and the Python reference keeps it, which is a byte difference that has
nothing to do with this rule (it is the same at 0.58.0, see STATE.md).

Each one's output is compared against truncating division computed here in Python, and the module is
read back with `wasm-tools print`: no signed division or remainder may survive in any of them. The
control program keeps the divisor in a local, which no rule can reduce, and must still contain
exactly one of each: that is what makes this gate able to see a reduction that only fires for
literals.

usage: divconst.py
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
WASM = "dist/dwc.wasm"
D = ["wasmtime", "run", WASM]
PY = [sys.executable, os.environ.get("DASM_PY", "tools/pydwc.py")]

DIVS = sorted(set(list(range(2, 41)) + [63, 97, 100, 127, 255, 257, 1000, 12345, 65535, 1000000,
                                       715827883, 1073741823, 2147483647,
                                       -2, -3, -7, -10, -1000, -12345, -2147483647]))
BOUNDS = [0, 1, -1, 2, -2, 3, -3, 6, -6, 7, -7, 8, -8, 9, -9, 10, -10, 100, -100, 255, -255,
          256, -256, 1000, -1000, 65535, -65535, 65536, -65536, 1000000, -1000000, 12345, -12345,
          2147483647, -2147483647, "MIN", 1073741824, -1073741824, 715827883, -715827883]
FORMS = {"var": "a[i]", "sum": "(a[i] + 3)", "mul": "(a[i] * 5)"}


def trunc(a, b):
    q = abs(a) // abs(b)
    return q if (a < 0) == (b < 0) else -q


def wrap32(v):
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v >= (1 << 31) else v


def pair(d):
    """the two lines that print one quotient and one remainder"""
    return "        print(k / %d);\n        print(k %% %d);\n" % (d, d)


def small_program():
    body = "".join(pair(d) for d in DIVS)
    return ("fn main() {\n    let k: i32 = -300;\n    while k <= 300 {\n" + body +
            "        k = k + 1;\n    }\n    return;\n}\n")


def forms_program(form):
    x = FORMS[form]
    body = "".join("        print(%s / %d);\n        print(%s %% %d);\n" % (x, d, x, d) for d in DIVS)
    fills = "".join("    a[%d] = %s;\n" % (i, "(-2147483647 - 1)" if v == "MIN" else "%d" % v)
                    for i, v in enumerate(BOUNDS))
    return ("memory 40;\narray a: i32[40];\nfn h(v: i32) -> i32 { return v + 1; }\nfn main() {\n" +
            fills + "    let i: i32 = 0;\n    while i < 40 {\n" + body +
            "        i = i + 1;\n    }\n    return;\n}\n")


NONNEG = """fn main() {
    let n: i32 = 60;
    let acc: i32 = 0;
    while n > 1 {
        acc = acc + n / 7 + n % 7;
        n = n - 1;
    }
    print(acc);
    return;
}
"""

CONTROL = """fn main() {
    let x: i32 = -7;
    let d: i32 = 7;
    print(x / d);
    print(x % d);
    return;
}
"""


def compile_with(cmd, src):
    return subprocess.run(cmd, input=src.encode(), capture_output=True, timeout=300)


def count_ops(module, names):
    open("/tmp/dv_op.wasm", "wb").write(module)
    out = subprocess.run(["wasm-tools", "print", "/tmp/dv_op.wasm"], capture_output=True, check=True).stdout.decode()
    return {n: out.count(n) for n in names}


def run_module(module):
    open("/tmp/dv.wasm", "wb").write(module)
    p = subprocess.run(["wasmtime", "run", "/tmp/dv.wasm"], capture_output=True, timeout=300)
    return p.returncode, p.stdout


def main():
    bad = 0
    checked = 0

    def check(name, src, want):
        nonlocal bad, checked
        a = compile_with(D, src)
        b = compile_with(PY, src)
        if a.returncode != 0 or b.returncode != 0:
            bad += 1
            print("FAIL compile %s: D %s / Python %s" % (name, a.stdout[:120], b.stdout[:120]))
            return None
        if a.stdout != b.stdout:
            bad += 1
            print("FAIL bytes %s: the D compiler and the Python reference disagree (%d vs %d bytes)"
                  % (name, len(a.stdout), len(b.stdout)))
            return None
        rc, out = run_module(a.stdout)
        if rc != 0 or out != want:
            bad += 1
            got = out.split(b"\n")
            exp = want.split(b"\n")
            where = next((i for i in range(min(len(got), len(exp))) if got[i] != exp[i]), None)
            print("FAIL result %s: %d lines, %d wanted, first difference at %s: got %r wanted %r"
                  % (name, len(got), len(exp), where,
                     got[where] if where is not None else None, exp[where] if where is not None else None))
            return None
        checked += len(want.split(b"\n")) - 1
        return a.stdout

    # small: every divisor against every dividend from -300 to 300
    want = []
    for k in range(-300, 301):
        for d in DIVS:
            want.append(trunc(k, d))
            want.append(k - trunc(k, d) * d)
    m = check("small", small_program(), ("\n".join(str(v) for v in want) + "\n").encode())
    if m is not None:
        ops = count_ops(m, ["i32.div_s", "i32.rem_s"])
        if ops["i32.div_s"] or ops["i32.rem_s"]:
            bad += 1
            print("FAIL reduction small: %d signed divisions and %d remainders survive"
                  % (ops["i32.div_s"], ops["i32.rem_s"]))

    # forms: the boundary dividends, five ways of writing the dividend
    for form in ("var", "sum", "mul"):
        want = []
        for v in BOUNDS:
            v = -2147483648 if v == "MIN" else v
            x = {"var": v, "sum": wrap32(v + 3), "mul": wrap32(v * 5)}[form]
            for d in DIVS:
                want.append(trunc(x, d))
                want.append(x - trunc(x, d) * d)
        m = check("forms/" + form, forms_program(form), ("\n".join(str(v) for v in want) + "\n").encode())
        if m is not None:
            ops = count_ops(m, ["i32.div_s", "i32.rem_s"])
            if ops["i32.div_s"] or ops["i32.rem_s"]:
                bad += 1
                print("FAIL reduction forms/%s: %d signed divisions and %d remainders survive"
                      % (form, ops["i32.div_s"], ops["i32.rem_s"]))

    # nonneg: the intervals prove the dividend is at least 2, so no correction is needed
    acc = 0
    n = 60
    while n > 1:
        acc = wrap32(acc + trunc(n, 7) + (n - trunc(n, 7) * 7))
        n -= 1
    check("nonneg", NONNEG, ("%d\n" % acc).encode())

    # control: a divisor in a local is never reduced, so both operations survive
    a = compile_with(D, CONTROL)
    if a.returncode != 0:
        bad += 1
        print("FAIL compile control: " + a.stdout.decode()[:200])
    else:
        ops = count_ops(a.stdout, ["i32.div_s", "i32.rem_s"])
        if ops["i32.div_s"] != 1 or ops["i32.rem_s"] != 1:
            bad += 1
            print("FAIL control: %d signed divisions and %d remainders, wanted exactly one of each"
                  % (ops["i32.div_s"], ops["i32.rem_s"]))
        rc, out = run_module(a.stdout)
        if rc != 0 or out != b"-1\n0\n":
            bad += 1
            print("FAIL control result: %r" % out)

    print("divconst: %d values checked, 7 programs, %d failures" % (checked, bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
