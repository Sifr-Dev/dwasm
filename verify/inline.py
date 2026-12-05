#!/usr/bin/env python3
"""Inlining of one-expression functions (0.35).

A function whose body is exactly `return <expr>;` and whose parameters are each read at most once is
replaced at its call site by that expression, with the arguments substituted for the parameters, when
the function is called exactly once in the program and every argument is a literal, a local read or a
global read (so the order the arguments are evaluated in cannot matter).

The argument is a variable in the cases that must keep their call, so that the compile-time
evaluation of 0.62 (verify/ceval.py) cannot fold the call first and hide what the inliner does.

Each case is checked four ways: the call instruction is gone from the caller (counted in
`wasm-tools print` output, with the caller found by a constant that only it contains), the program
prints what it printed before, the module validates, and the compiler in D and the Python reference
produce the same bytes.

usage: inline.py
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

# name, program, a constant only the caller has (to find its function), calls it must make, output
INLINE = {
    "one parameter": ("""fn add7(x: i32) -> i32 {
    return x + 7;
}
fn main() -> i32 {
    let v: i32 = 35;
    print(add7(v));
    return 0;
}
""", "i32.const 35", 1, b"42\n"),
    "two parameters": ("""fn mix(a: i32, b: i32) -> i32 {
    return a * 100 + b;
}
fn main() -> i32 {
    let v: i32 = 3;
    print(mix(v, 4));
    return 0;
}
""", "i32.const 3", 1, b"304\n"),
    "a local argument": ("""fn half(x: i32) -> i32 {
    return x / 2;
}
fn main() -> i32 {
    let v: i32 = 50;
    print(half(v));
    return 0;
}
""", "i32.const 50", 1, b"25\n"),
}

INLINE["called twice"] = ("""fn one(x: i32) -> i32 {
    return x - 40;
}
fn main() -> i32 {
    let p: i32 = 70;
    let q: i32 = 71;
    print(one(p) + one(q));
    return 0;
}
""", "i32.const 70", 1, b"61\n")

KEEP = {
    "the parameter is read twice": ("""fn dbl(x: i32) -> i32 {
    return x + x;
}
fn main() -> i32 {
    let v: i32 = 21;
    print(dbl(v));
    return 0;
}
""", "i32.const 21", 2, b"42\n"),
    "a body with a local": ("""fn inc(x: i32) -> i32 {
    let y: i32 = x + 1;
    return y;
}
fn main() -> i32 {
    let v: i32 = 41;
    print(inc(v));
    return 0;
}
""", "i32.const 41", 2, b"42\n"),
    "an argument with a call": ("""fn id(x: i32) -> i32 {
    return x;
}
fn twice(x: i32) -> i32 {
    return x + x;
}
fn main() -> i32 {
    let v: i32 = 3;
    print(id(twice(v)));
    return 0;
}
""", "i32.const 3", 3, b"6\n"),
}


def run(cmd, src, timeout=60):
    p = subprocess.run(cmd, input=src.encode(), capture_output=True, timeout=timeout)
    return p.returncode, p.stdout, p.stderr


def functions(module):
    """the printed text of every function in the module"""
    open("/tmp/inline.wasm", "wb").write(module)
    text = subprocess.run(["wasm-tools", "print", "/tmp/inline.wasm"], capture_output=True).stdout.decode("utf-8", "replace")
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
    return text, out


def calls_in(func_text):
    return sum(1 for line in func_text.split("\n") if line.strip().startswith("call "))


def validate(module):
    open("/tmp/inline_valid.wasm", "wb").write(module)
    return subprocess.run(["wasm-tools", "validate", "/tmp/inline_valid.wasm"], capture_output=True).returncode == 0


bad = 0
n = 0


def check(label, ok, detail=""):
    global bad
    if not ok:
        bad += 1
        print("FAIL %s %s" % (label, detail))


for table, label in ((INLINE, "inline"), (KEEP, "keep")):
    for name, (src, marker, want_calls, want_out) in table.items():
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
        text, funcs = functions(od)
        caller = [f for f in funcs if marker in f]
        check(name, len(caller) == 1, "found %d functions holding %r" % (len(caller), marker))
        if len(caller) != 1:
            continue
        check(name, calls_in(caller[0]) == want_calls, "the caller makes %d calls, wanted %d"
              % (calls_in(caller[0]), want_calls))
        open("/tmp/inline_run.wasm", "wb").write(od)
        out = subprocess.run(["wasmtime", "run", "/tmp/inline_run.wasm"], capture_output=True).stdout
        check(name, out == want_out, "output %r, wanted %r" % (out, want_out))
        rn, on, _ = run(NODE, src)
        check(name, on == od, "Node gives different bytes")
        if bad == before:
            print("ok   %-6s %-26s %5d bytes, %d call(s) in the caller" % (label, name, len(od), want_calls))

print("inline: %d cases, %d failures" % (n, bad))
sys.exit(1 if bad else 0)
