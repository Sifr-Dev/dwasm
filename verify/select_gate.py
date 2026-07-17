#!/usr/bin/env python3
"""An if whose two arms assign one value becomes select.

`if c { x = a } else { x = b }` is a branch, and a branch on data the processor cannot predict costs a
misprediction. The same statement is `x = select(a, b, c)`, which has no branch. select evaluates both values,
so the pass only fires when both expressions cannot trap: a division by zero, a remainder, an array read that
fails its bounds check, or a call would run where the branch would not have. The gate counts `select` in the
module, requires the program's output to be unchanged, the module to validate, and the D compiler and the
Python reference to produce the same bytes.

The keep cases are the other half: different targets, a call, an array read, a division, no else, and an arm
with two statements all keep their branch.

usage: select.py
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
    "the collatz branch": ("""fn steps(start: i64) -> i32 {
    let n: i64 = start;
    let c: i32 = 0;
    while n != 1 {
        if n % 2 == 0 {
            n = n / 2;
        } else {
            n = 3 * n + 1;
        }
        c = c + 1;
    }
    return c;
}
fn main() -> i32 {
    print(steps(27));
    return 0;
}
""", 0, b"111\n"),
    "the larger of two values": ("""fn main() -> i32 {
    let a: i32 = 3;
    let b: i32 = 9;
    let m: i32 = 0;
    if a > b {
        m = a;
    } else {
        m = b;
    }
    print(m);
    return 0;
}
""", 1, b"9\n"),
    "a 64 bit target": ("""fn main() -> i32 {
    let a: i64 = 3;
    let b: i64 = 9000000000;
    let m: i64 = 0;
    if a > b {
        m = a;
    } else {
        m = b;
    }
    print(m);
    return 0;
}
""", 1, b"9000000000\n"),
}

KEEP = {
    "arms that assign different variables": ("""fn main() -> i32 {
    let c: i32 = 1;
    let m: i32 = 0;
    let n: i32 = 0;
    if c == 1 {
        m = 4;
    } else {
        n = 5;
    }
    print(m + n);
    return 0;
}
""", 0, b"4\n"),
    "an arm that calls": ("""fn f(x: i32) -> i32 {
    let i: i32 = 0;
    while i < 3 {
        x = x + i;
        i = i + 1;
    }
    return x + 1;
}
fn main() -> i32 {
    let c: i32 = 1;
    let m: i32 = 0;
    if c == 1 {
        m = f(1);
    } else {
        m = 2;
    }
    print(m);
    return 0;
}
""", 1, b"5\n"),
    "an arm that reads an array": ("""array a: i32[4];
fn main() -> i32 {
    let c: i32 = 1;
    let m: i32 = 0;
    a[2] = 7;
    if c == 1 {
        m = a[2];
    } else {
        m = 2;
    }
    print(m);
    return 0;
}
""", 0, b"7\n"),
    "an arm that divides": ("""fn main() -> i32 {
    let c: i32 = 1;
    let d: i32 = 0;
    let m: i32 = 0;
    if c == 2 {
        m = 10 / d;
    } else {
        m = 2;
    }
    print(m);
    return 0;
}
""", 0, b"2\n"),
    "an if without else": ("""fn main() -> i32 {
    let c: i32 = 1;
    let m: i32 = 0;
    if c == 1 {
        m = 4;
    }
    print(m);
    return 0;
}
""", 0, b"4\n"),
    "an arm with two statements": ("""fn main() -> i32 {
    let c: i32 = 1;
    let m: i32 = 0;
    let t: i32 = 0;
    if c == 1 {
        t = 3;
        m = t;
    } else {
        m = 2;
    }
    print(m);
    return 0;
}
""", 0, b"3\n"),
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
    for name, (src, want_sel, want_out) in table.items():
        n += 1
        before = bad
        rd, od, _ = run(D, src)
        rp, op, ep = run(PY, src)
        check(name, rd == 0 and rp == 0, "rejected: wasmtime %d %r, python %d %r"
              % (rd, od[:60], rp, (op or ep)[:60]))
        if rd != 0:
            continue
        check(name, od == op, "D and the Python reference differ (%d and %d bytes)" % (len(od), len(op)))
        open("/tmp/select.wasm", "wb").write(od)
        text = subprocess.run(["wasm-tools", "print", "/tmp/select.wasm"],
                              capture_output=True).stdout.decode("utf-8", "replace")
        sels = text.count("select")
        check(name, sels == want_sel, "the module has %d select(s), wanted %d" % (sels, want_sel))
        ok = subprocess.run(["wasm-tools", "validate", "/tmp/select.wasm"], capture_output=True).returncode == 0
        check(name, ok, "the module does not validate")
        out = subprocess.run(["wasmtime", "run", "/tmp/select.wasm"], capture_output=True).stdout
        check(name, out == want_out, "output %r, wanted %r" % (out, want_out))
        rn, on, _ = run(NODE, src)
        check(name, on == od, "Node gives different bytes")
        if bad == before:
            print("ok   %-6s %-40s %5d bytes, %d select(s)" % (label, name, len(od), sels))

print("select: %d cases, %d failures" % (n, bad))
sys.exit(1 if bad else 0)
