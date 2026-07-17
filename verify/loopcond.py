#!/usr/bin/env python3
"""A loop's branch is taken on the condition being false, and an integer comparison says that directly.

`while cond { body }` emits the condition, `i32.eqz`, then `br_if`, which is one instruction more than
needed when the condition is a comparison of two integers: the inverse comparison is the branch condition.
The keep cases are the shapes that must stay: a condition that is not a comparison at all (`&&` of two
comparisons yields a value with no inverse), and a float comparison, where `lt` followed by `eqz` is not
`ge` when a NaN is involved.

The metric is the number of `eqz` in the module. Every program here prints an i32 through the same helper,
so the gate compiles one program with no loop first and uses its count as the baseline: a loop whose
condition is an integer comparison must add nothing to it, and a kept condition must add exactly one.

usage: loopcond.py
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
WASM = os.environ.get("DASM_WASM", "dist/dwc.wasm")
D = ["wasmtime", "run", WASM]
NODE = ["node", "host/run_stdio.mjs", WASM]
PY = [sys.executable, os.environ.get("DASM_PY", "tools/pydwc.py")]


def run(cmd, src, timeout=60):
    r = subprocess.run(cmd, input=src.encode(), capture_output=True, timeout=timeout)
    return r.returncode, r.stdout, r.stderr


BASE = """fn main() -> i32 {
    print(7);
    return 0;
}
"""

CASES = {
    # the plain shape: one comparison, inverted instead of eqz'd
    "a less-than loop": ("""fn main() -> i32 {
    let i: i32 = 0;
    let s: i32 = 0;
    while i < 100 {
        s = s + i;
        i = i + 1;
    }
    print(s);
    return 0;
}
""", 0, b"4950\n"),
    # an i64 comparison
    "a greater-or-equal i64 loop": ("""fn main() -> i32 {
    let i: i64 = 100;
    let s: i32 = 0;
    while i >= 0 {
        s = s + 1;
        i = i - 1;
    }
    print(s);
    return 0;
}
""", 0, b"101\n"),
    # a loop that never runs: the inverted condition has to be true at entry
    "a loop that does not run": ("""fn main() -> i32 {
    let i: i32 = 0;
    let s: i32 = 5;
    while i > 0 {
        s = s + i;
        i = i - 1;
    }
    print(s);
    return 0;
}
""", 0, b"5\n"),
    # not a comparison: no inverse exists, so the eqz stays
    "a conjunction of two comparisons": ("""fn main() -> i32 {
    let i: i32 = 0;
    let s: i32 = 0;
    while i < 100 && s < 4000 {
        s = s + i;
        i = i + 1;
    }
    print(s);
    return 0;
}
""", 1, b"4005\n"),
    # a float comparison keeps the eqz, because lt then eqz is not ge with a NaN
    "a float comparison": ("""fn main() -> i32 {
    let f: f64 = 0.0;
    let n: i32 = 0;
    while f < 2.5 {
        f = f + 0.5;
        n = n + 1;
    }
    print(n);
    return 0;
}
""", 1, b"5\n"),
}

bad = 0
n = 0


def check(label, ok, detail=""):
    global bad
    if not ok:
        bad += 1
        print("FAIL %s %s" % (label, detail))


def eqz_count(wasm_bytes, path):
    open(path, "wb").write(wasm_bytes)
    text = subprocess.run(["wasm-tools", "print", path],
                          capture_output=True).stdout.decode("utf-8", "replace")
    return text.count("eqz"), text


rb, ob, eb = run(D, BASE)
if rb != 0:
    print("FAIL the baseline program did not compile: %r" % (ob[:80],))
    sys.exit(1)
base, _ = eqz_count(ob, "/tmp/loopcond_base.wasm")

for name, (src, want_extra, want_out) in CASES.items():
    n += 1
    before = bad
    rd, od, _ = run(D, src)
    rp, op, ep = run(PY, src)
    check(name, rd == 0 and rp == 0, "rejected: wasmtime %d %r, python %d %r"
          % (rd, od[:60], rp, (op or ep)[:60]))
    if rd != 0:
        continue
    check(name, od == op, "D and the Python reference differ (%d and %d bytes)" % (len(od), len(op)))
    got, text = eqz_count(od, "/tmp/loopcond.wasm")
    check(name, got == base + want_extra,
          "the module has %d eqz, the baseline is %d, wanted %d" % (got, base, base + want_extra))
    ok = subprocess.run(["wasm-tools", "validate", "/tmp/loopcond.wasm"], capture_output=True).returncode == 0
    check(name, ok, "the module does not validate")
    if want_out is not None:
        out = subprocess.run(["wasmtime", "run", "/tmp/loopcond.wasm"], capture_output=True).stdout
        check(name, out == want_out, "output %r, wanted %r" % (out, want_out))
    rn, on, _ = run(NODE, src)
    check(name, on == od, "Node gives different bytes")
    if bad == before:
        print("ok   %-6s %-38s %5d bytes, %d eqz over a baseline of %d"
              % ("run", name, len(od), got, base))

print("loopcond: %d cases, %d failures" % (n, bad))
sys.exit(1 if bad else 0)
