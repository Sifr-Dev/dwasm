#!/usr/bin/env python3
"""An array access stepped by the loop's induction variable walks a pointer.

`a[i * 100 + j]` inside a loop over j rebuilds the whole address every iteration: a multiply, an add, a shift
and the base. When the index is `c * x + k` with x the loop's induction variable, c and k constants and the
body incrementing x by a constant stride s, the address itself is an induction variable: it starts at
`base + (c * x0 + k) * esize` and advances by `c * s * esize` each iteration. The gate counts the multiplies
that sit inside a loop body, requires the program's output to be unchanged, the module to validate, and the D
compiler and the Python reference to produce the same bytes.

The keep cases are the other half: an index variable assigned twice in the body, a stride that is not a
constant, and an index that is not affine in the induction variable all keep their address arithmetic.

usage: iv.py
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
    "a row-major inner loop": ("""array a: i32[10000];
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
    "a stride of one, no constant term": ("""array a: i32[100];
fn main() -> i32 {
    let i: i32 = 0;
    while i < 100 {
        a[i] = i + 2;
        i = i + 1;
    }
    i = 0;
    let s: i32 = 0;
    while i < 100 {
        s = s + a[i];
        i = i + 1;
    }
    print(s);
    return 0;
}
""", 0, b"5150\n"),
}

KEEP = {
    "the index assigned twice in the body": ("""array a: i32[10000];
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
            j = j + 2;
            j = j + 1;
        }
        i = i + 1;
    }
    print(s);
    return 0;
}
""", 1, b"16998300\n"),
    "a stride that is not a constant": ("""array a: i32[10000];
fn main() -> i32 {
    let i: i32 = 0;
    while i < 10000 {
        a[i] = i;
        i = i + 1;
    }
    i = 0;
    let s: i32 = 0;
    let st: i32 = 2;
    while i < 100 {
        let j: i32 = 0;
        while j < 100 {
            s = s + a[i * 100 + j];
            j = j + st;
        }
        i = i + 1;
    }
    print(s);
    return 0;
}
""", 1, b"24995000\n"),
    "an index that is not affine": ("""array a: i32[10000];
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
            s = s + a[i + j * j];
            j = j + 1;
        }
        i = i + 1;
    }
    print(s);
    return 0;
}
""", 1, b"33330000\n"),
}


def muls_in_loops(text):
    """(multiplies inside the innermost loop, multiplies inside any loop).

    The first is the number that matters: code inside the innermost loop runs once per iteration of
    the hot loop, and the pass removes the multiply from the address of every affine access there.
    The second also counts a loop's prologue, where the pointer arithmetic is computed once before
    it starts (and, for a nested loop, once per iteration of the loop around it)."""
    stack = []
    loops = 0
    deepest = 0
    muls = []
    for line in text.split("\n"):
        t = line.strip()
        if t.startswith("loop ;; label"):
            stack.append(True)
            loops += 1
            deepest = max(deepest, loops)
        elif t.startswith("block ;; label") or t.startswith("if ;; label"):
            stack.append(False)
        elif t == "end":
            if stack and stack.pop():
                loops -= 1
        elif t == "i32.mul" and loops > 0:
            muls.append(loops)
    inner = sum(1 for m in muls if m == deepest)
    return (inner, len(muls))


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
    for name, (src, want_muls, want_out) in table.items():
        n += 1
        before = bad
        rd, od, _ = run(D, src)
        rp, op, ep = run(PY, src)
        check(name, rd == 0 and rp == 0, "rejected: wasmtime %d %r, python %d %r"
              % (rd, od[:60], rp, (op or ep)[:60]))
        if rd != 0:
            continue
        check(name, od == op, "D and the Python reference differ (%d and %d bytes)" % (len(od), len(op)))
        open("/tmp/iv.wasm", "wb").write(od)
        text = subprocess.run(["wasm-tools", "print", "/tmp/iv.wasm"],
                              capture_output=True).stdout.decode("utf-8", "replace")
        inner, total = muls_in_loops(text)
        check(name, inner == want_muls, "the innermost loop carries %d multiply(s), wanted %d (any loop: %d)"
              % (inner, want_muls, total))
        ok = subprocess.run(["wasm-tools", "validate", "/tmp/iv.wasm"], capture_output=True).returncode == 0
        check(name, ok, "the module does not validate")
        out = subprocess.run(["wasmtime", "run", "/tmp/iv.wasm"], capture_output=True).stdout
        check(name, out == want_out, "output %r, wanted %r" % (out, want_out))
        rn, on, _ = run(NODE, src)
        check(name, on == od, "Node gives different bytes")
        if bad == before:
            print("ok   %-6s %-40s %5d bytes, %d multiply(s) in the innermost loop (%d in any)"
                  % (label, name, len(od), inner, total))

print("iv: %d cases, %d failures" % (n, bad))
sys.exit(1 if bad else 0)
