#!/usr/bin/env python3
"""A function returns two values: `-> i32, i32`, `return a, b;`, `let p, q = f(...)`.

A function declared with two result types returns both on the wasm stack, which is the multi-value
extension: the function's type carries two results and no memory is involved. The only places a
two-result call may appear are a let with two names, which binds both, and a statement of its own,
which drops both. Anywhere else it is rejected, because one of the two values would be lost.

Every case must print the value the source says, on both compilers, the module must validate, and the
two compilers must agree byte for byte. The fire cases must also show a function type with two results
in the printed module, which is what proves the pair went through the type section.

usage: pairret.py
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
WASM = os.environ.get("DASM_WASM", "dist/dwc.wasm")
D = ["wasmtime", "run", WASM]
NODE = ["node", "host/run_stdio.mjs", WASM]
PY = [sys.executable, os.environ.get("DASM_PYDWC", "tools/pydwc.py")]


def run(cmd, src, timeout=60):
    r = subprocess.run(cmd, input=src.encode(), capture_output=True, timeout=timeout)
    return r.returncode, r.stdout, r.stderr


CASES = {
    # both results used, in a loop, so the pair is carried across a back edge
    "a pair used in a loop": ("""fn divmod2(a: i32, b: i32) -> i32, i32 {
    return a / b, a % b;
}

fn main() -> i32 {
    let i: i32 = 0;
    let acc: i32 = 0;
    while i < 100 {
        let x, y = divmod2(i + 7, 3);
        acc = acc + x * 4 + y;
        i = i + 1;
    }
    print(acc);
    return 0;
}
""", b"7500\n"),
    # a pair bound once, both names read once
    "a pair bound once": ("""fn two(a: i32) -> i32, i32 {
    return a, a + 1;
}

fn main() -> i32 {
    let p, q = two(3);
    print(p);
    print(q);
    return 0;
}
""", b"3\n4\n"),
    # two result types that differ
    "two different types": ("""fn widen(a: i32) -> i32, i64 {
    return a, i64(a) * 1000000000;
}

fn main() -> i32 {
    let small, big = widen(7);
    print(small);
    print(i32(big / 1000000000));
    return 0;
}
""", b"7\n7\n"),
    # a pair call on its own drops both results
    "a pair call as a statement": ("""fn two(a: i32) -> i32, i32 {
    return a, a * a;
}

fn main() -> i32 {
    two(5);
    let x, y = two(6);
    print(x + y);
    return 0;
}
""", b"42\n"),
    # a pair returned from inside a branch
    "a pair returned from a branch": ("""fn pick(a: i32) -> i32, i32 {
    if a > 10 {
        return a, a * 2;
    }
    return 1, 2;
}

fn main() -> i32 {
    let x, y = pick(12);
    print(x);
    print(y);
    let u, v = pick(3);
    print(u);
    print(v);
    return 0;
}
""", b"12\n24\n1\n2\n"),
    # the pair survives a call chain: one pair function calling another
    "a pair through a second function": ("""fn inner(a: i32) -> i32, i32 {
    return a + 1, a + 2;
}

fn outer(a: i32) -> i32, i32 {
    let p, q = inner(a);
    return p * 10, q * 10;
}

fn main() -> i32 {
    let x, y = outer(5);
    print(x);
    print(y);
    return 0;
}
""", b"60\n70\n"),
}

REJECT = {
    # a pair call inside an expression would lose one of the two values
    "a pair call in an expression": """fn two(a: i32) -> i32, i32 {
    return a, a + 1;
}

fn main() -> i32 {
    let acc: i32 = 0;
    acc = acc + two(1);
    print(acc);
    return 0;
}
""",
    "a pair call as an argument": """fn two(a: i32) -> i32, i32 {
    return a, a + 1;
}

fn one(a: i32) -> i32 {
    return a;
}

fn main() -> i32 {
    print(one(two(1)));
    return 0;
}
""",
    # the return shapes have to match the signature
    "two values from a one-value function": """fn two(a: i32) -> i32 {
    return a, a + 1;
}

fn main() -> i32 {
    print(two(1));
    return 0;
}
""",
    "one value from a two-value function": """fn two(a: i32) -> i32, i32 {
    return a;
}

fn main() -> i32 {
    let x, y = two(1);
    print(x);
    return 0;
}
""",
    # the let needs a call that returns two values
    "two names on a one-value call": """fn one(a: i32) -> i32 {
    return a;
}

fn main() -> i32 {
    let x, y = one(1);
    print(x);
    return 0;
}
""",
    "two names on an expression": """fn main() -> i32 {
    let x, y = 1 + 2;
    print(x);
    return 0;
}
""",
    # main is the entry point, so it cannot leave two values on the stack
    "main with two results": """fn main() -> i32, i32 {
    return 1, 2;
}
""",
}

bad = 0
n = 0


def check(label, ok, detail=""):
    global bad
    if not ok:
        bad += 1
        print("FAIL %s %s" % (label, detail))


for name, (src, want_out) in CASES.items():
    n += 1
    before = bad
    rd, od, ed = run(D, src)
    rp, op, ep = run(PY, src)
    check(name, rd == 0 and rp == 0, "rejected: wasmtime %d %r, python %d %r"
          % (rd, od[:80], rp, (op or ep)[:120]))
    if rd != 0:
        continue
    check(name, od == op, "D and the Python reference differ (%d and %d bytes)" % (len(od), len(op)))
    open("/tmp/pairret.wasm", "wb").write(od)
    text = subprocess.run(["wasm-tools", "print", "/tmp/pairret.wasm"],
                          capture_output=True).stdout.decode("utf-8", "replace")
    pairs = text.count("(result i32 i32)") + text.count("(result i32 i64)")
    check(name, pairs > 0, "the module has no function type with two results")
    ok = subprocess.run(["wasm-tools", "validate", "/tmp/pairret.wasm"], capture_output=True).returncode == 0
    check(name, ok, "the module does not validate")
    out = subprocess.run(["wasmtime", "run", "/tmp/pairret.wasm"], capture_output=True).stdout
    check(name, out == want_out, "output %r, wanted %r" % (out, want_out))
    rn, on, _ = run(NODE, src)
    check(name, on == od, "Node gives different bytes")
    if bad == before:
        print("ok   %-6s %-38s %5d bytes, %d pair type(s)" % ("run", name, len(od), pairs))

for name, src in REJECT.items():
    n += 1
    before = bad
    rd, od, ed = run(D, src)
    rp, op, ep = run(PY, src)
    check(name, rd != 0, "dwasm accepted it (%d bytes)" % len(od))
    check(name, rp != 0, "the Python reference accepted it (%d bytes)" % len(op))
    if bad == before:
        print("ok   %-6s %-38s rejected" % ("reject", name))

print("%d cases, %d failures" % (n, bad))
sys.exit(1 if bad else 0)
