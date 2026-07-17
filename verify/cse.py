#!/usr/bin/env python3
"""Common subexpression elimination inside one statement (0.36).

When both sides of a binary node are the same pure expression of at least three nodes, the compiler
evaluates it once into a temporary local and reads it back for the second side. A call, an array read
and a division or remainder are never commoned: each can trap, and a call can have an effect.

Each case is checked four ways: the operation is counted inside the function that holds a marker
constant (the module's helpers have loops of their own, so counting the whole module would count
them), the program prints what it printed before, the module validates, and the compiler in D and the
Python reference produce the same bytes.

usage: cse.py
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

# name, program, marker constant in the function to look at, the instruction counted, how many the
# function must keep, expected output
CSE = {
    "the same product twice": ("""fn main() -> i32 {
    let a: i32 = 303;
    let b: i32 = 5;
    print((a * b) * (a * b));
    return 0;
}
""", "i32.const 303", "i32.mul", 2, b"2295225\n"),
    "the same sum twice": ("""fn main() -> i32 {
    let a: i32 = 220;
    let b: i32 = 44;
    print((a + b) * (a + b));
    return 0;
}
""", "i32.const 220", "i32.add", 1, b"69696\n"),
    "inside a loop body": ("""fn main() -> i32 {
    let a: i32 = 202;
    let b: i32 = 3;
    let i: i32 = 0;
    let s: i32 = 0;
    while i < 4 {
        s = s + (a * b) * (a * b);
        i = i + 1;
    }
    print(s);
    return 0;
}
""", "i32.const 202", "i32.mul", 2, b"1468944\n"),
    "the same i64 product twice": ("""fn main() {
    let a: i64 = 3000000000;
    let b: i64 = 7;
    print((a * b) + (a * b));
}
""", "i64.const 3000000000", "i64.mul", 1, b"42000000000\n"),
    "the same i64 sum twice": ("""fn main() {
    let a: i64 = 1000000000;
    let b: i64 = 3;
    print((a + b) * (a + b));
}
""", "i64.const 1000000000", "i64.add", 1, b"1000000006000000009\n"),
}

KEEP = {
    "a leaf twice": ("""fn main() -> i32 {
    let x: i32 = 707;
    print(x * x);
    return 0;
}
""", "i32.const 707", "i32.mul", 1, b"499849\n"),
    "different operands": ("""fn main() -> i32 {
    let a: i32 = 202;
    let b: i32 = 3;
    let c: i32 = 4;
    print((a * b) * (a * c));
    return 0;
}
""", "i32.const 202", "i32.mul", 3, b"489648\n"),
    # the divisor is read from an array, not written as a literal: a literal divisor is a multiply by a
    # magic number since 0.59, and there would be no division left to keep
    "a division twice": ("""array v: i32[1];
fn main() -> i32 {
    let a: i32 = 100;
    v[0] = 3;
    print((a / v[0]) * (a / v[0]));
    return 0;
}
""", "i32.const 100", "i32.div_s", 2, b"1089\n"),
    "an array read twice": ("""array v: i32[2];
fn main() -> i32 {
    let i: i32 = 0;
    v[0] = 606;
    v[1] = 7;
    print(v[i] * v[i]);
    return 0;
}
""", "i32.const 606", "i32.load", 2, b"367236\n"),
    "an i64 division twice": ("""fn main() {
    let a: i64 = 100000;
    print((a / 3) * (a / 3));
}
""", "i64.const 100000", "i64.div_s", 2, b"1111088889\n"),
}


def run(cmd, src, timeout=60):
    p = subprocess.run(cmd, input=src.encode(), capture_output=True, timeout=timeout)
    return p.returncode, p.stdout, p.stderr


def functions(module):
    open("/tmp/cse.wasm", "wb").write(module)
    text = subprocess.run(["wasm-tools", "print", "/tmp/cse.wasm"], capture_output=True).stdout.decode("utf-8", "replace")
    out = []
    depth = 0
    cur = None
    for line in text.split("\n"):
        st = line.strip()
        if cur is None and st.startswith("(func "):
            cur = [st]
            depth = st.count("(") - st.count(")")
            continue
        if cur is not None:
            cur.append(st)
            depth += st.count("(") - st.count(")")
            if depth <= 0:
                out.append("\n".join(cur))
                cur = None
    return out


def validate(module):
    open("/tmp/cse_valid.wasm", "wb").write(module)
    return subprocess.run(["wasm-tools", "validate", "/tmp/cse_valid.wasm"], capture_output=True).returncode == 0


bad = 0
n = 0


def check(label, ok, detail=""):
    global bad
    if not ok:
        bad += 1
        print("FAIL %s %s" % (label, detail))


for table, label in ((CSE, "cse"), (KEEP, "keep")):
    for name, (src, marker, needle, want, want_out) in table.items():
        n += 1
        before = bad
        rd, od, _ = run(D, src)
        rp, op, ep = run(PY, src)
        check(name, rd == 0 and rp == 0, "rejected: wasmtime %d %r, python %d %r"
              % (rd, od[:60], rp, (op or ep)[:60]))
        if rd != 0:
            continue
        check(name, od == op, "D and the Python reference differ (%d and %d bytes)" % (len(od), len(op)))
        check(name, validate(od), "the module does not validate")
        funcs = [f for f in functions(od) if marker in f]
        check(name, len(funcs) == 1, "found %d functions holding %r" % (len(funcs), marker))
        if len(funcs) != 1:
            continue
        got = funcs[0].count(needle)
        check(name, got == want, "%s appears %d times in the function, wanted %d" % (needle, got, want))
        open("/tmp/cse_run.wasm", "wb").write(od)
        out = subprocess.run(["wasmtime", "run", "/tmp/cse_run.wasm"], capture_output=True).stdout
        check(name, out == want_out, "output %r, wanted %r" % (out, want_out))
        rn, on, _ = run(NODE, src)
        check(name, on == od, "Node gives different bytes")
        if bad == before:
            print("ok   %-4s %-26s %5d bytes, %s x%d" % (label, name, len(od), needle, want))

print("cse: %d cases, %d failures" % (n, bad))
sys.exit(1 if bad else 0)
