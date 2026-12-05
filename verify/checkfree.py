#!/usr/bin/env python3
"""A bounds check the loop has already proved is not emitted.

When a `while` condition is `i < N` with `N` a literal, the body does not assign `i`, and an array of
size `N` is read or written at `a[i]` in that body, the check is redundant: the loop condition already
says the index is in range. The gate counts the check instructions (`i32.ge_u`) in the module, requires
the program's output to be unchanged, the module to validate, and the D compiler and the Python reference
to produce the same bytes.

The keep cases are the other half: a body that assigns the index keeps its check.

Two cases that used to keep one are proved now: `a[i + 1]` under `i < 9` and a loop bound narrower than
the array, both by 0.46's range analysis, which knows the value the counter started at. The check counter
sees both forms, `i32.ge_u` for the index and `i32.lt_u` for the distance of a pointer.

usage: checkfree.py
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
    "a loop that bounds its index": ("""array a: i32[10];
fn main() -> i32 {
    let i: i32 = 0;
    let s: i32 = 0;
    while i < 10 {
        a[i] = i * 2;
        i = i + 1;
    }
    i = 0;
    while i < 10 {
        s = s + a[i];
        i = i + 1;
    }
    print(s);
    return 0;
}
""", 0, b"90\n"),
    "a stride after the access": ("""array a: i32[10];
fn main() -> i32 {
    let i: i32 = 0;
    while i < 10 {
        a[i] = 7;
        i = i + 2;
    }
    print(a[8]);
    return 0;
}
""", 0, b"7\n"),
    "a write in the loop": ("""array a: i32[4];
fn main() -> i32 {
    let i: i32 = 0;
    while i < 4 {
        a[i] = 7;
        i = i + 1;
    }
    print(a[3]);
    return 0;
}
""", 0, b"7\n"),
}

KEEP = {
    "an index the loop does not bound": ("""array a: i32[10];
fn main() -> i32 {
    let i: i32 = 0;
    while i < 9 {
        a[i + 1] = 7;
        i = i + 1;
    }
    print(a[9]);
    return 0;
}
""", 0, b"7\n"),
    "a bound that does not cover the array": ("""array a: i32[12];
fn main() -> i32 {
    let i: i32 = 0;
    while i < 10 {
        a[i] = 7;
        i = i + 1;
    }
    print(a[9]);
    return 0;
}
""", 0, b"7\n"),
    "an access after the index is reassigned": ("""array a: i32[10];
fn main() -> i32 {
    let i: i32 = 0;
    while i < 10 {
        i = i + 1;
        if i < 10 {
            a[i] = 7;
        }
    }
    print(a[9]);
    return 0;
}
""", 1, b"7\n"),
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
    for name, (src, want_checks, want_out) in table.items():
        n += 1
        before = bad
        rd, od, _ = run(D, src)
        rp, op, ep = run(PY, src)
        check(name, rd == 0 and rp == 0, "rejected: wasmtime %d %r, python %d %r"
              % (rd, od[:60], rp, (op or ep)[:60]))
        if rd != 0:
            continue
        check(name, od == op, "D and the Python reference differ (%d and %d bytes)" % (len(od), len(op)))
        open("/tmp/checkfree.wasm", "wb").write(od)
        text = subprocess.run(["wasm-tools", "print", "/tmp/checkfree.wasm"],
                              capture_output=True).stdout.decode("utf-8", "replace")
        # 0.46: an access walked by a pointer carries its check as a distance comparison instead
        checks = text.count("i32.ge_u") + text.count("i32.lt_u")
        check(name, checks == want_checks, "the module has %d bounds checks, wanted %d" % (checks, want_checks))
        open("/tmp/checkfree_valid.wasm", "wb").write(od)
        ok = subprocess.run(["wasm-tools", "validate", "/tmp/checkfree_valid.wasm"], capture_output=True).returncode == 0
        check(name, ok, "the module does not validate")
        out = subprocess.run(["wasmtime", "run", "/tmp/checkfree_valid.wasm"], capture_output=True).stdout
        check(name, out == want_out, "output %r, wanted %r" % (out, want_out))
        rn, on, _ = run(NODE, src)
        check(name, on == od, "Node gives different bytes")
        if bad == before:
            print("ok   %-6s %-32s %5d bytes, %d check(s)" % (label, name, len(od), checks))

print("checkfree: %d cases, %d failures" % (n, bad))
sys.exit(1 if bad else 0)
