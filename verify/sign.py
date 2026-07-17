#!/usr/bin/env python3
"""A dividend that cannot be negative needs no sign fixup.

`x / 2^k` and `x % 2^k` on a signed x cost a shift pair and a subtraction: the sign of the dividend has to
be folded back in. When the loop's intervals say the dividend cannot be negative at that point, the fixup
is not emitted and the operations become `x >> k` and `x & (2^k - 1)`.

The gate counts `i32.shr_s` in the module, which is what the fixup is built from (two of them: the sign
mask and the shift of the corrected value), requires the
program's output to be unchanged, the module to validate, and the D compiler and the Python reference to
produce the same bytes.

The keep case is the other half: a loop whose condition says `n != 1` bounds no sign, so its division keeps
the fixup.

usage: sign.py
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


def run(cmd, src, timeout=60):
    r = subprocess.run(cmd, input=src.encode(), capture_output=True, timeout=timeout)
    return r.returncode, r.stdout, r.stderr


CASES = {
    # n > 1 says n is at least 2 inside the body, so n / 2 needs no fixup
    "a dividend that cannot be negative": ("""fn main() -> i32 {
    let n: i32 = 100;
    let c: i32 = 0;
    while n > 1 {
        n = n / 2;
        c = c + 1;
    }
    print(c);
    return 0;
}
""", 0, b"6\n"),
    # the same loop with n % 4: no fixup, and the remainder is an and
    "a remainder that cannot be negative": ("""fn main() -> i32 {
    let n: i32 = 100;
    let s: i32 = 0;
    while n > 1 {
        s = s + n % 4;
        n = n - 1;
    }
    print(s);
    return 0;
}
""", 0, b"149\n"),
    # 0.59: the mark that says the dividend cannot be negative lives in the same field as the link of a
    # call's argument chain. A division that is the first of two arguments had its link read as a proof and
    # lost the fixup, and `band(b / 16, 255)` with b = -100 printed 249 instead of 250.
    "a division as the first of two arguments": ("""fn f(b: i32) -> i32 { return band(b / 16, 255); }
fn main() -> i32 { print(f(-100)); return 0; }
""", 2, b"250\n"),
    "a remainder as the first of two arguments": ("""fn g(b: i32) -> i32 { return band(b % 16, 255); }
fn main() -> i32 { print(g(-100)); return 0; }
""", 2, b"252\n"),
    # n != 1 bounds no sign, so the fixup stays
    "a loop that does not bound the sign": ("""fn main() -> i32 {
    let n: i32 = 100;
    let c: i32 = 0;
    while n != 1 {
        n = n / 2;
        c = c + 1;
    }
    print(c);
    return 0;
}
""", 2, b"6\n"),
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
    open("/tmp/sign.wasm", "wb").write(od)
    text = subprocess.run(["wasm-tools", "print", "/tmp/sign.wasm"],
                          capture_output=True).stdout.decode("utf-8", "replace")
    fixups = text.count("i32.shr_s")
    check(name, fixups == want_fixups, "the module has %d sign fixup shift(s), wanted %d" % (fixups, want_fixups))
    ok = subprocess.run(["wasm-tools", "validate", "/tmp/sign.wasm"], capture_output=True).returncode == 0
    check(name, ok, "the module does not validate")
    out = subprocess.run(["wasmtime", "run", "/tmp/sign.wasm"], capture_output=True).stdout
    check(name, out == want_out, "output %r, wanted %r" % (out, want_out))
    rn, on, _ = run(NODE, src)
    check(name, on == od, "Node gives different bytes")
    if bad == before:
        print("ok   %-5s %-38s %5d bytes, %d fixup shift(s)" % ("kept" if want_fixups else "plain",
                                                                name, len(od), fixups))

print("sign: %d cases, %d failures" % (n, bad))
sys.exit(1 if bad else 0)
