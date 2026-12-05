#!/usr/bin/env python3
"""Dead function elimination with renumbering.

A function that no call, export or `_start` reaches is not emitted, and every function index after it
moves down: the function section, the code section, the export section and every `call` immediate.

The argument is a variable where a call has to survive, so that the compile-time evaluation of 0.62
(verify/ceval.py) cannot fold the call away and drop the functions this gate counts.

Each case is checked five ways: the function count in `wasm-tools print` is the expected one, a constant
that only a dropped function contained is gone from the printed module, the program prints what it
printed before, the module validates, and the D compiler and the Python reference produce the same bytes.

usage: deadfn.py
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

# name, program, functions the module must end up with, constants that must be gone, output
CASES = {
    "an uncalled function": ("""fn unused(x: i32) -> i32 {
    return x * 3 + 1234;
}
fn main() -> i32 {
    print(42);
    return 0;
}
""", 5, ["i32.const 1234"], b"42\n"),
    "a helper inlined at its only call": ("""fn add7(x: i32) -> i32 {
    return x + 7;
}
fn main() -> i32 {
    let v: i32 = 35;
    print(add7(v));
    return 0;
}
""", 5, [], b"42\n"),
    "two uncalled functions, one calling the other": ("""fn u2(x: i32) -> i32 {
    return x + 888;
}
fn u1(x: i32) -> i32 {
    return u2(x) + 999;
}
fn main() -> i32 {
    print(42);
    return 0;
}
""", 5, ["i32.const 888", "i32.const 999"], b"42\n"),
    "a function reached only through a third": ("""fn deep(x: i32) -> i32 {
    return x + 3;
}
fn middle(x: i32) -> i32 {
    let y: i32 = x * 2;
    return deep(y);
}
fn unused(x: i32) -> i32 {
    return x + 4321;
}
fn main() -> i32 {
    let v: i32 = 19;
    print(middle(v));
    return 0;
}
""", 6, ["i32.const 4321"], b"41\n"),
    "an exported function nothing calls": ("""export fn square(x: i32) -> i32 {
    return x * x;
}
fn main() -> i32 {
    print(42);
    return 0;
}
""", 6, [], b"42\n"),
    "a mutually recursive pair that is called": ("""fn a(x: i32) -> i32 {
    if x < 1 {
        return 1;
    }
    return b(x - 1);
}
fn b(x: i32) -> i32 {
    return a(x) + 2;
}
fn main() -> i32 {
    let v: i32 = 3;
    print(a(v));
    return 0;
}
""", 7, [], b"7\n"),
}


def run(cmd, src, timeout=60):
    p = subprocess.run(cmd, input=src.encode(), capture_output=True, timeout=timeout)
    return p.returncode, p.stdout, p.stderr


def printed(module):
    open("/tmp/deadfn.wasm", "wb").write(module)
    return subprocess.run(["wasm-tools", "print", "/tmp/deadfn.wasm"], capture_output=True).stdout.decode("utf-8", "replace")


bad = 0
n = 0


def check(label, ok, detail=""):
    global bad
    if not ok:
        bad += 1
        print("FAIL %s %s" % (label, detail))


for name, (src, want_funcs, gone, want_out) in CASES.items():
    n += 1
    before = bad
    rd, od, _ = run(D, src)
    rp, op, ep = run(PY, src)
    check(name, rd == 0 and rp == 0, "rejected: wasmtime %d %r, python %d %r"
          % (rd, od[:60], rp, (op or ep)[:60]))
    if rd != 0:
        continue
    check(name, od == op, "D and the Python reference differ (%d and %d bytes)" % (len(od), len(op)))
    text = printed(od)
    funcs = sum(1 for line in text.split("\n") if line.strip().startswith("(func "))
    check(name, funcs == want_funcs, "the module has %d functions, wanted %d" % (funcs, want_funcs))
    for marker in gone:
        check(name, marker not in text, "%r survived, the function holding it should be gone" % marker)
    open("/tmp/deadfn_valid.wasm", "wb").write(od)
    ok = subprocess.run(["wasm-tools", "validate", "/tmp/deadfn_valid.wasm"], capture_output=True).returncode == 0
    check(name, ok, "the module does not validate")
    out = subprocess.run(["wasmtime", "run", "/tmp/deadfn_valid.wasm"], capture_output=True).stdout
    check(name, out == want_out, "output %r, wanted %r" % (out, want_out))
    rn, on, _ = run(NODE, src)
    check(name, on == od, "Node gives different bytes")
    if bad == before:
        print("ok   %-38s %5d bytes, %d functions" % (name, len(od), funcs))

print("deadfn: %d cases, %d failures" % (n, bad))
sys.exit(1 if bad else 0)
