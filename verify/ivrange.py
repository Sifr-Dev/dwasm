#!/usr/bin/env python3
"""The range of a loop's counter decides whether an access needs a check at all.

`while i < N` with `N` a literal says i is at most N - 1 inside the body; the value i was given
immediately before the loop says where it starts. Together that is an interval, and when every index the
access can take is inside the array, no check is emitted: not the index check, and not the distance check
of the pointer 0.44 walks the access with.

The keep cases are the other half: a counter whose value before the loop is not a literal (so the interval
has no lower end), an index whose interval reaches below zero, and a computed bound wider than the array.
All three keep their check.

usage: ivrange.py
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
    # a[i * 100 + j] with i in 0..99 and j in 0..99 is inside a[10000] for every iteration
    "a row-major inner loop": ("""array a: i32[10000];
fn main() -> i32 {
    let i: i32 = 0;
    while i < 10000 {
        a[i] = i;
        i = i + 1;
    }
    let s: i32 = 0;
    i = 0;
    while i < 100 {
        let j: i32 = 0;
        while j < 100 {
            s = s + a[i * 100 + j];
            j = j + 1;
        }
        i = i + 1;
    }
    print(s);
    return 0;
}
""", 0, b"49995000\n"),
    # a declaration sits between the reset and the loop, and the start value is still known
    "a declaration between the reset and the loop": ("""array a: i32[10000];
fn main() -> i32 {
    let i: i32 = 0;
    while i < 10000 {
        a[i] = i;
        i = i + 1;
    }
    i = 0;
    let s: i32 = 0;
    while i < 100 {
        let j: i32 = 0;
        while j < 100 {
            s = s + a[i * 100 + j];
            j = j + 1;
        }
        i = i + 1;
    }
    print(s);
    return 0;
}
""", 0, b"49995000\n"),
    # the statement before the loop is not a literal assignment, so i starts anywhere
    "a counter with no literal before the loop": ("""array a: i32[20];
fn main() -> i32 {
    let i: i32 = 0;
    i = i + 1;
    while i < 10 {
        a[i] = 7;
        i = i + 1;
    }
    print(a[9]);
    return 0;
}
""", 1, b"7\n"),
    # a computed bound the intervals cannot cover: j runs 50, 57, ... up to 119 over a[100], so the
    # check stays even though both ends of the interval are known (this program traps at j = 106)
    "a bound wider than the array": ("""array f: i32[100];
fn main() -> i32 {
    let n: i32 = 60;
    let j: i32 = n - 10;
    while j < n * 2 {
        f[j] = 1;
        j = j + 7;
    }
    print(j);
    return 0;
}
""", 1, None),
    # a[i - 5] with i from 0 reaches -5, so the check stays (this program traps, so it is not run)
    "an index that can be negative": ("""array a: i32[10];
fn main() -> i32 {
    let i: i32 = 0;
    while i < 10 {
        a[i - 5] = 7;
        i = i + 1;
    }
    print(a[0]);
    return 0;
}
""", 1, None),
}

bad = 0
n = 0


def check(label, ok, detail=""):
    global bad
    if not ok:
        bad += 1
        print("FAIL %s %s" % (label, detail))


for name, (src, want_checks, want_out) in CASES.items():
    n += 1
    before = bad
    rd, od, _ = run(D, src)
    rp, op, ep = run(PY, src)
    check(name, rd == 0 and rp == 0, "rejected: wasmtime %d %r, python %d %r"
          % (rd, od[:60], rp, (op or ep)[:60]))
    if rd != 0:
        continue
    check(name, od == op, "D and the Python reference differ (%d and %d bytes)" % (len(od), len(op)))
    open("/tmp/ivrange.wasm", "wb").write(od)
    text = subprocess.run(["wasm-tools", "print", "/tmp/ivrange.wasm"],
                          capture_output=True).stdout.decode("utf-8", "replace")
    checks = text.count("i32.ge_u") + text.count("i32.lt_u")
    check(name, checks == want_checks, "the module has %d bounds check(s), wanted %d" % (checks, want_checks))
    ok = subprocess.run(["wasm-tools", "validate", "/tmp/ivrange.wasm"], capture_output=True).returncode == 0
    check(name, ok, "the module does not validate")
    if want_out is not None:
        out = subprocess.run(["wasmtime", "run", "/tmp/ivrange.wasm"], capture_output=True).stdout
        check(name, out == want_out, "output %r, wanted %r" % (out, want_out))
    rn, on, _ = run(NODE, src)
    check(name, on == od, "Node gives different bytes")
    if bad == before:
        print("ok   %-5s %-42s %5d bytes, %d check(s)" % ("run" if want_out is not None else "compile",
                                                          name, len(od), checks))

print("ivrange: %d cases, %d failures" % (n, bad))
sys.exit(1 if bad else 0)
