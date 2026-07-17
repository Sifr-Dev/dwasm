#!/usr/bin/env python3
"""A proved index inside a call argument needs no bounds check, in both compilers.

`while i < N { print(f(v[i])); i = i + 1; }` has an index the loop condition already bounded, so the check
is dead. This compiler dropped it and the Python reference kept it, 9 bytes, because its walk over the
statement never looked inside a call's arguments: it pushed the argument list on its stack and a list is not
a node, so the walk stopped there. Nothing caught it, because the gap kernels have no call inside a loop body
over a proved index.

Each case below compiles with both compilers and the bytes must match, the module must validate, the output
must be the same, and the number of `i32.ge_u` (the inline check for a variable index) must be the expected
count, so a compiler that starts checking again fails here rather than in a size table.

usage: rgwalk.py
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
WASM = os.environ.get("DASM_WASM", "dist/dwc.wasm")
PYC = [sys.executable, os.environ.get("DASM_PY", "tools/pydwc.py")]

CASES = {
    # the shape that was wrong: the index is an argument of a call inside the loop body
    "index as a call argument": ("""array v: i32[10];
fn id(x: i32) -> i32 { return x; }
fn main() -> i32 {
    let i: i32 = 0;
    while i < 10 {
        v[i] = i;
        i = i + 1;
    }
    i = 0;
    while i < 10 {
        print(id(v[i]));
        i = i + 1;
    }
    return 0;
}
""", 0, b"0\n1\n2\n3\n4\n5\n6\n7\n8\n9\n"),
    # two calls deep, so the walk has to pass two argument lists
    "index two calls deep": ("""array v: i32[8];
fn id(x: i32) -> i32 { return x; }
fn twice(x: i32) -> i32 { return id(id(x)); }
fn main() -> i32 {
    let i: i32 = 0;
    while i < 8 {
        v[i] = i * i;
        i = i + 1;
    }
    i = 0;
    let s: i32 = 0;
    while i < 8 {
        s = s + twice(v[i]);
        i = i + 1;
    }
    print(s);
    return 0;
}
""", 0, b"140\n"),
    # the index inside a call argument of a call inside an if condition
    "index in a call under an if": ("""array v: i32[6];
fn id(x: i32) -> i32 { return x; }
fn main() -> i32 {
    let i: i32 = 0;
    while i < 6 {
        v[i] = i;
        i = i + 1;
    }
    i = 0;
    while i < 6 {
        if id(v[i]) > 3 {
            print(v[i]);
        }
        i = i + 1;
    }
    return 0;
}
""", 0, b"4\n5\n"),
    # keep case: an index no loop has bounded, inside a call argument, keeps its check
    "unproved index keeps its check": ("""array v: i32[10];
fn id(x: i32) -> i32 { return x; }
fn main() -> i32 {
    let k: i32 = 3;
    v[k] = 7;
    print(id(v[k]));
    return 0;
}
""", 2, b"7\n"),
}

bad = 0
for name, (src, want_checks, want_out) in CASES.items():
    n = 0
    rd = subprocess.run(["wasmtime", "run", WASM], input=src.encode(), capture_output=True, timeout=120)
    rp = subprocess.run(PYC, input=src.encode(), capture_output=True, timeout=300)
    if rd.returncode != 0 or rp.returncode != 0:
        bad += 1
        print("FAIL %-38s rejected: D %d, reference %d" % (name, rd.returncode, rp.returncode))
        continue
    if rd.stdout != rp.stdout:
        bad += 1
        print("FAIL %-38s bytes differ: %d and %d" % (name, len(rd.stdout), len(rp.stdout)))
        continue
    open("/tmp/rgwalk.wasm", "wb").write(rd.stdout)
    if subprocess.run(["wasm-tools", "validate", "/tmp/rgwalk.wasm"], capture_output=True).returncode != 0:
        bad += 1
        print("FAIL %-38s does not validate" % name)
        continue
    text = subprocess.run(["wasm-tools", "print", "/tmp/rgwalk.wasm"],
                          capture_output=True).stdout.decode("utf-8", "replace")
    checks = text.count("i32.ge_u")
    if checks != want_checks:
        bad += 1
        print("FAIL %-38s %d inline checks, wanted %d" % (name, checks, want_checks))
        continue
    if want_out is not None:
        out = subprocess.run(["wasmtime", "run", "/tmp/rgwalk.wasm"], capture_output=True).stdout
        if out != want_out:
            bad += 1
            print("FAIL %-38s output %r, wanted %r" % (name, out[:40], want_out[:40]))
            continue
    print("ok   %-38s %5d bytes, %d inline check(s)" % (name, len(rd.stdout), checks))

print("rgwalk: %d cases, %d failures" % (len(CASES), bad))
sys.exit(1 if bad else 0)
