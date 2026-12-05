#!/usr/bin/env python3
"""A dividend a branch's condition proved a multiple of 2^k needs no sign fixup.

`n / 2` for a signed `n` costs two shifts, an add and a subtraction to fix up a negative dividend. Inside
`if n % 2 == 0 { n = n / 2 }` the dividend is even, so the quotient is `n >> 1` for either sign and none of
that is needed. The same holds in the else branch of `if n % 2 != 0`, for `x % 2^k == 0` with any k, and for
a comparison written with the literal on the left.

The keep cases are the other half: a division with no such guard, and a guard whose power of two is smaller
than the divisor's (a multiple of 2 is not a multiple of 4). Both keep the fixup.

The metric is the number of `i64.const 63` and `i32.const 31` in the module: the fixup of a division by 2
broadcasts the sign with that constant and shifts by it again, so it appears twice, and the fixup of a
division by 4 appears once. Nothing else in these programs emits either constant.

usage: even.py
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
WASM = os.environ.get("DASM_WASM", "dist/dwc.wasm")
D = ["wasmtime", "run", WASM]
NODE = ["node", "host/run_stdio.mjs", WASM]
PY = [sys.executable, os.environ.get("DASM_PY", "tools/pydwc.py")]


def run(cmd, src, timeout=60):
    r = subprocess.run(cmd, input=src.encode(), capture_output=True, timeout=timeout)
    return r.returncode, r.stdout, r.stderr


CASES = {
    # the collatz shape: the halving sits in the branch that proved n even
    "a halving inside the even branch": ("""fn steps(start: i64) -> i32 {
    let n: i64 = start;
    let c: i32 = 0;
    while n != 1 {
        if n % 2 == 0 {
            n = n / 2;
        } else {
            n = 3 * n + 1;
        }
        c = c + 1;
    }
    return c;
}
fn main() -> i32 {
    print(steps(27));
    print(steps(97));
    return 0;
}
""", 0, b"111\n118\n"),
    # the same guard read the other way round: the else branch has the even value
    "a halving inside the else branch": ("""fn steps(start: i64) -> i32 {
    let n: i64 = start;
    let c: i32 = 0;
    while n != 1 {
        if n % 2 != 0 {
            n = 3 * n + 1;
        } else {
            n = n / 2;
        }
        c = c + 1;
    }
    return c;
}
fn main() -> i32 {
    print(steps(27));
    return 0;
}
""", 0, b"111\n"),
    # a multiple of 4, proved by the same condition with a bigger power
    "a division by four under a four-guard": ("""fn main() -> i32 {
    let n: i32 = 0;
    let s: i32 = 0;
    let x: i32 = 0;
    while n < 100 {
        x = n * 4;
        if x % 4 == 0 {
            s = s + x / 4;
        }
        n = n + 1;
    }
    print(s);
    return 0;
}
""", 0, b"4950\n"),
    # no guard at all, so the fixup stays: `n != 0` bounds no sign, and 0.48 cannot prove it either
    "a halving with no guard": ("""fn main() -> i32 {
    let n: i32 = 100;
    let s: i32 = 0;
    while n != 0 {
        s = s + n / 2;
        n = n - 1;
    }
    print(s);
    return 0;
}
""", 2, b"2500\n"),
    # a guard on 2 says nothing about a divisor of 4
    "a four-guard that does not reach four": ("""fn main() -> i32 {
    let n: i32 = 0;
    let s: i32 = 0;
    let x: i32 = 0;
    while n < 100 {
        x = n * 2;
        if x % 2 == 0 {
            s = s + x / 4;
        }
        n = n + 1;
    }
    print(s);
    return 0;
}
""", 1, b"2450\n"),
    # the guard dies when the branch assigns the name it proved even
    "a guard broken by an assignment": ("""fn main() -> i32 {
    let n: i32 = 100;
    let s: i32 = 0;
    while n > 0 {
        if n % 2 == 0 {
            n = n + 1;
            s = s + n / 2;
        }
        n = n - 1;
    }
    print(s);
    return 0;
}
""", 2, None),
}

bad = 0
n = 0


def check(label, ok, detail=""):
    global bad
    if not ok:
        bad += 1
        print("FAIL %s %s" % (label, detail))


for name, (src, want_fixups, want_out) in CASES.items():
    n += 1
    before = bad
    rd, od, _ = run(D, src)
    rp, op, ep = run(PY, src)
    check(name, rd == 0 and rp == 0, "rejected: wasmtime %d %r, python %d %r"
          % (rd, od[:60], rp, (op or ep)[:60]))
    if rd != 0:
        continue
    check(name, od == op, "D and the Python reference differ (%d and %d bytes)" % (len(od), len(op)))
    open("/tmp/even.wasm", "wb").write(od)
    text = subprocess.run(["wasm-tools", "print", "/tmp/even.wasm"],
                          capture_output=True).stdout.decode("utf-8", "replace")
    fixups = text.count("i64.const 63") + text.count("i32.const 31")
    check(name, fixups == want_fixups, "the module has %d sign fixup(s), wanted %d" % (fixups, want_fixups))
    ok = subprocess.run(["wasm-tools", "validate", "/tmp/even.wasm"], capture_output=True).returncode == 0
    check(name, ok, "the module does not validate")
    if want_out is not None:
        out = subprocess.run(["wasmtime", "run", "/tmp/even.wasm"], capture_output=True).stdout
        check(name, out == want_out, "output %r, wanted %r" % (out, want_out))
    rn, on, _ = run(NODE, src)
    check(name, on == od, "Node gives different bytes")
    if bad == before:
        print("ok   %-7s %-42s %5d bytes, %d fixup(s)" % ("run" if want_out is not None else "compile",
                                                          name, len(od), fixups))

print("even: %d cases, %d failures" % (n, bad))
sys.exit(1 if bad else 0)
