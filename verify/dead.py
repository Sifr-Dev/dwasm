#!/usr/bin/env python3
"""Dead code is not emitted (0.33).

Each case is a program with a marker constant inside a region that can never run: after a
`return`, after `trap()`, in the body of `while 0`, in the branch an `if` on a literal does
not take. The gate requires, for every case:

1. the marker does not appear in the module (counted in `wasm-tools print`, which shows
   `i32.const 12345` once per emitted constant),
2. the program still prints what the live code prints, under wasmtime and under Node,
3. the module validates with `wasm-tools validate`,
4. the compiler in D and the Python reference produce the same bytes.

The mirror cases must keep their marker: `if 1`, a `while` whose condition is not a literal,
and a dead region that declares a local, which this release leaves in place on purpose
(declaring the local without its code is a separate change, and a local that is skipped
would shift the index of every local after it).

usage: dead.py [WASMTIME]
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
WASM = "dist/dwc.wasm"
D = ["wasmtime", "run", WASM]
NODE = ["node", "host/run_stdio.mjs", WASM]
# DASM_PY lets the mutation check point this gate at a mutated copy of the reference
PY = [sys.executable, os.environ.get("DASM_PY", "tools/pydwc.py")]
MARK = 12345

DEAD = {
    "after return": """fn main() -> i32 {
    print(1);
    return 0;
    print(%d);
}
""" % MARK,
    "after trap": """fn main() -> i32 {
    print(1);
    trap();
    print(%d);
    return 0;
}
""" % MARK,
    "while 0": """fn main() -> i32 {
    let x: i32 = 0;
    while 0 {
        print(%d);
        x = x + 1;
    }
    print(x);
    return 0;
}
""" % MARK,
    "if 0": """fn main() -> i32 {
    if 0 { print(%d); }
    print(2);
    return 0;
}
""" % MARK,
    "if 1 else": """fn main() -> i32 {
    if 1 { print(3); } else { print(%d); }
    return 0;
}
""" % MARK,
    "dead nested": """fn main() -> i32 {
    return 0;
    if 1 { while 1 { print(%d); } }
}
""" % MARK,
}

KEEP = {
    "if 1": """fn main() -> i32 {
    if 1 { print(%d); }
    return 0;
}
""" % MARK,
    "while not literal": """fn main() -> i32 {
    let n: i32 = 0;
    while n < 1 {
        print(%d);
        n = n + 1;
    }
    return 0;
}
""" % MARK,
    "dead region declares a local": """fn main() -> i32 {
    return 0;
    let x: i32 = %d;
    print(x);
}
""" % MARK,
}


def run(cmd, src, timeout=60):
    p = subprocess.run(cmd, input=src.encode(), capture_output=True, timeout=timeout)
    return p.returncode, p.stdout, p.stderr


def marker_count(module):
    open("/tmp/dead_count.wasm", "wb").write(module)
    p = subprocess.run(["wasm-tools", "print", "/tmp/dead_count.wasm"], capture_output=True)
    return p.stdout.count(("i32.const %d" % MARK).encode())


def validate(module):
    open("/tmp/dead_valid.wasm", "wb").write(module)
    p = subprocess.run(["wasm-tools", "validate", "/tmp/dead_valid.wasm"], capture_output=True)
    return p.returncode == 0


bad = 0
n = 0


def check(label, ok, detail=""):
    global bad
    if not ok:
        bad += 1
        print("FAIL %s %s" % (label, detail))


for name, src in DEAD.items():
    n += 1
    before = bad
    rd, od, _ = run(D, src)
    rp, op, ep = run(PY, src)
    check(name, rd == 0 and rp == 0, "rejected: wasmtime rc %d %r, python rc %d %r" % (rd, od[:60], rp, ep[:60]))
    if rd != 0:
        continue
    check(name, od == op, "D and the Python reference differ (%d and %d bytes)" % (len(od), len(op)))
    check(name, validate(od), "the module does not validate")
    m = marker_count(od)
    check(name, m == 0, "the marker is still emitted %d time(s)" % m)
    rn, on, _ = run(NODE, src)
    check(name, on == od, "Node gives different bytes (%d against %d)" % (len(on), len(od)))
    # the live code must still do its job: run both modules and compare their output
    open("/tmp/dead.wasm", "wb").write(od)
    a = subprocess.run(["wasmtime", "run", "/tmp/dead.wasm"], capture_output=True)
    open("/tmp/dead_py.wasm", "wb").write(op)
    b = subprocess.run(["wasmtime", "run", "/tmp/dead_py.wasm"], capture_output=True)
    check(name, a.stdout == b.stdout and a.returncode == b.returncode, "output differs: %r against %r" % (a.stdout, b.stdout))
    if bad == before:
        print("ok   dead %-18s %5d bytes, marker gone, output %r" % (name, len(od), a.stdout.strip()))

for name, src in KEEP.items():
    n += 1
    before = bad
    rd, od, _ = run(D, src)
    rp, op, _ = run(PY, src)
    check(name, rd == 0 and rp == 0, "rejected: wasmtime rc %d, python rc %d" % (rd, rp))
    if rd != 0:
        continue
    check(name, od == op, "D and the Python reference differ (%d and %d bytes)" % (len(od), len(op)))
    check(name, validate(od), "the module does not validate")
    m = marker_count(od)
    check(name, m >= 1, "the marker was removed but the code can run")
    if bad == before:
        print("ok   keep %-18s %5d bytes, marker kept (%d)" % (name, len(od), m))

print("dead code: %d cases, %d failures" % (n, bad))
sys.exit(1 if bad else 0)
