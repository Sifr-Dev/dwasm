#!/usr/bin/env python3
"""A remainder tested against zero is an `and`.

`(x % 2^k) == 0` is emitted as `x - (x / 2^k) * 2^k` compared with zero, which is the strength reduction of the
division followed by a shift back and a subtraction. The same test is `(x & (2^k-1)) == 0`, because `x % 2^k` is
zero exactly when the low k bits of x are zero, which holds for negative x too: the sign of the remainder never
matters to a comparison against zero. The gate counts the shift-back (`i32.shl`/`i64.shl`) in the module, requires
the program's output to be unchanged, the module to validate, and the D compiler and the Python reference to
produce the same bytes.

0.48 removes the shift-back from the last two keep cases as well: the loop bound `i < 100` with `i`
starting at 0 says the dividend cannot be negative, so the fixup is not emitted there either.

The keep cases are the other half: a divisor that is not a power of two, and a comparison against something other
than zero, keep the full remainder.

usage: remtest.py
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
WASM = "dist/dwc.wasm"
D = ["wasmtime", "run", WASM]
NODE = ["node", "host/run_stdio.mjs", WASM]
PY = [sys.executable, os.environ.get("DASM_PY", "tools/pydwc.py")]

PROVED = {
    "a 32 bit remainder tested against zero": ("""fn main() -> i32 {
    let i: i32 = 0;
    let c: i32 = 0;
    while i < 100 {
        if i % 8 == 0 {
            c = c + 1;
        }
        i = i + 1;
    }
    print(c);
    return 0;
}
""", "shift", 0, b"13\n"),
    "a 64 bit remainder tested against not zero": ("""fn main() -> i32 {
    let n: i64 = 1;
    let c: i32 = 0;
    while n < 20 {
        if n % 2 != 0 {
            c = c + 1;
        }
        n = n + 1;
    }
    print(c);
    return 0;
}
""", "shift", 0, b"10\n"),
    "a product as the dividend": ("""fn main() -> i32 {
    let i: i32 = 0;
    let c: i32 = 0;
    while i < 50 {
        if (i * 3) % 4 == 0 {
            c = c + 1;
        }
        i = i + 1;
    }
    print(c);
    return 0;
}
""", "shift", 0, b"13\n"),
    "a negative dividend": ("""fn main() -> i32 {
    let a: i32 = -8;
    let b: i32 = -7;
    print(a % 8 == 0);
    print(b % 8 == 0);
    print(a % 8 != 0);
    print(b % 8 != 0);
    return 0;
}
""", "shift", 0, b"1\n0\n0\n1\n"),
}

KEEP = {
    # the divisor is a name, not a literal: a literal divisor is a multiply by a magic number since 0.59,
    # and there would be no remainder left to keep
    "a divisor that is not a power of two": ("""fn main() -> i32 {
    let i: i32 = 0;
    let c: i32 = 0;
    let d: i32 = 3;
    while i < 100 {
        if i % d == 0 {
            c = c + 1;
        }
        i = i + 1;
    }
    print(c);
    return 0;
}
""", "i32.rem_s", 1, b"34\n"),
    "compared against one": ("""fn main() -> i32 {
    let i: i32 = 0;
    let c: i32 = 0;
    while i < 100 {
        if i % 8 == 1 {
            c = c + 1;
        }
        i = i + 1;
    }
    print(c);
    return 0;
}
""", "shift", 0, b"13\n"),
    "not equal to two": ("""fn main() -> i32 {
    let i: i32 = 0;
    let c: i32 = 0;
    while i < 100 {
        if i % 8 != 2 {
            c = c + 1;
        }
        i = i + 1;
    }
    print(c);
    return 0;
}
""", "shift", 0, b"87\n"),
}


def run(cmd, src, timeout=60):
    p = subprocess.run(cmd, input=src.encode(), capture_output=True, timeout=timeout)
    return p.returncode, p.stdout, p.stderr


bad = 0
n = 0


def check(label, ok, detail=""):
    global bad
    if not ok:
        bad += 1
        print("FAIL %s %s" % (label, detail))


for table, label in ((PROVED, "proved"), (KEEP, "keep")):
    for name, (src, want_tails, want_count, want_out) in table.items():
        n += 1
        before = bad
        rd, od, _ = run(D, src)
        rp, op, ep = run(PY, src)
        check(name, rd == 0 and rp == 0, "rejected: wasmtime %d %r, python %d %r"
              % (rd, od[:60], rp, (op or ep)[:60]))
        if rd != 0:
            continue
        check(name, od == op, "D and the Python reference differ (%d and %d bytes)" % (len(od), len(op)))
        open("/tmp/remtest.wasm", "wb").write(od)
        text = subprocess.run(["wasm-tools", "print", "/tmp/remtest.wasm"],
                              capture_output=True).stdout.decode("utf-8", "replace")
        tails = text.count("i32.shl") + text.count("i64.shl") if want_tails == "shift" else text.count(want_tails)
        check(name, tails == want_count, "the module has %d %s, wanted %d" % (tails, want_tails, want_count))
        ok = subprocess.run(["wasm-tools", "validate", "/tmp/remtest.wasm"], capture_output=True).returncode == 0
        check(name, ok, "the module does not validate")
        out = subprocess.run(["wasmtime", "run", "/tmp/remtest.wasm"], capture_output=True).stdout
        check(name, out == want_out, "output %r, wanted %r" % (out, want_out))
        rn, on, _ = run(NODE, src)
        check(name, on == od, "Node gives different bytes")
        if bad == before:
            print("ok   %-6s %-40s %5d bytes, %d %s" % (label, name, len(od), tails, want_tails))

print("remtest: %d cases, %d failures" % (n, bad))
sys.exit(1 if bad else 0)
