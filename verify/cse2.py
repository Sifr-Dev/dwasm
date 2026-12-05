#!/usr/bin/env python3
"""A value already in a local is read from that local, not computed again.

When a statement assigns a pure expression to a local, and a later statement in the same block holds
the same expression, no statement in between assigns that local, and the expression is built only from
locals and literals with operators that cannot trap, the later occurrence reads the local instead. The
count of the expression's operator in `wasm-tools print` must drop, the program's output must be
unchanged, the module must validate, and both compilers must write the same bytes.

The keep cases are the other half: an assignment to a local the expression reads, a division (which can
trap, so the two evaluations are not the same computation), and an expression that differs by one
operand must all keep both occurrences.

usage: cse2.py
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
WASM = "dist/dwc.wasm"
D = ["wasmtime", "run", WASM]
PY = [sys.executable, os.environ.get("DASM_PY", "tools/pydwc.py")]

PROVED = {
    "a repeated expression in the next statement": ("""fn main() -> i32 {
    let a: i32 = 3;
    let b: i32 = 5;
    let x: i32 = a * b + 7;
    let y: i32 = (a * b + 7) * 2;
    print(x + y);
    return 0;
}
""", "i32.mul", 2, b"66\n"),
    "a value reused after the local is reassigned": ("""fn main() -> i32 {
    let a: i32 = 3;
    let b: i32 = 5;
    let s: i32 = 0;
    s = a * b + 7;
    s = s + (a * b + 7);
    print(s);
    return 0;
}
""", "i32.mul", 1, b"44\n"),
}

KEEP = {
    "an assignment to a local the expression reads": ("""fn main() -> i32 {
    let a: i32 = 3;
    let b: i32 = 5;
    let x: i32 = a * b + 7;
    a = 9;
    let y: i32 = (a * b + 7) * 2;
    print(x + y);
    return 0;
}
""", "i32.mul", 3, b"126\n"),
    "a division, which can trap": ("""fn main() -> i32 {
    let a: i32 = 12;
    let b: i32 = 3;
    let x: i32 = a / b;
    let y: i32 = a / b;
    print(x + y);
    return 0;
}
""", "i32.div_s", 2, b"8\n"),
    "an expression that differs by one operand": ("""fn main() -> i32 {
    let a: i32 = 3;
    let b: i32 = 5;
    let x: i32 = a * b + 7;
    let y: i32 = (a * b + 8) * 2;
    print(x + y);
    return 0;
}
""", "i32.mul", 3, b"68\n"),
}


def main_body(text):
    """the printed body of the function _start calls, since the print helpers carry their own arithmetic"""
    funcs = {}
    cur = None
    for line in text.splitlines():
        head = line.strip()
        if head.startswith("(func (;"):
            cur = head.split("(;")[1].split(";)")[0]
            funcs[cur] = []
        elif cur is not None:
            funcs[cur].append(line)
            if head == ")":
                cur = None
    start = text.split('(export "_start" (func ')[1].split(")")[0]
    body = "\n".join(funcs[start])
    called = body.split("call ")[1].split("\n")[0].split(")")[0].strip()
    return "\n".join(funcs[called])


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
    for name, (src, op, want_count, want_out) in table.items():
        n += 1
        rd, od, _ = run(D, src)
        rp, op_out, ep = run(PY, src)
        check(name, rd == 0 and rp == 0, "rejected: wasmtime %d %r, python %d %r"
              % (rd, od[:60], rp, (op_out or ep)[:60]))
        if rd != 0:
            continue
        check(name, od == op_out, "D and the Python reference differ (%d and %d bytes)" % (len(od), len(op_out)))
        open("/tmp/cse2_case.wasm", "wb").write(od)
        out = subprocess.run(["wasmtime", "run", "/tmp/cse2_case.wasm"], capture_output=True).stdout
        check(name, out == want_out, "output %r, wanted %r" % (out, want_out))
        p = subprocess.run(["wasm-tools", "validate", "/tmp/cse2_case.wasm"], capture_output=True)
        check(name, p.returncode == 0, "module does not validate: %r" % p.stderr[:80])
        p = subprocess.run(["wasm-tools", "print", "/tmp/cse2_case.wasm"], capture_output=True)
        got = main_body(p.stdout.decode("utf-8", "replace")).count(op)
        check(name, got == want_count, "the module has %d %s, wanted %d" % (got, op, want_count))

print("cse2: %d cases, %d failures" % (n, bad))
sys.exit(1 if bad else 0)
