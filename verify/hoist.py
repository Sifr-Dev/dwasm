#!/usr/bin/env python3
"""Loop-invariant code motion (0.34).

An expression inside a `while` body whose leaves do not change in the loop is evaluated
once, before the loop, into a reserved temporary local; the body reads it back. Each case
here is checked four ways:

1. the operations of the invariant expression appear outside the loop body and not inside
   it, in `wasm-tools print` output (the loop body is the text between `loop` and its
   matching `end`),
2. the program prints what it printed before, computed here by running the module,
3. the module validates with `wasm-tools validate`,
4. the compiler in D and the Python reference produce the same bytes.

The cases that must NOT be hoisted are checked too: an expression that reads the loop's
variable, a division whose divisor is not a non-zero literal (hoisting would move when it
traps), and an array read (it can trap and its address can change).

usage: hoist.py
"""
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
WASM = "dist/dwc.wasm"
D = ["wasmtime", "run", WASM]
NODE = ["node", "host/run_stdio.mjs", WASM]
PY = [sys.executable, os.environ.get("DASM_PY", "tools/pydwc.py")]

HOIST = {
    # (name, program, the instruction that must leave the loop body, expected output,
    #  how many of that instruction the loop body keeps)
    "product of two locals": ("""fn main() -> i32 {
    let a: i32 = 3;
    let b: i32 = 4;
    let i: i32 = 0;
    let s: i32 = 0;
    while i < 5 {
        s = s + a * b;
        i = i + 1;
    }
    print(s);
    return 0;
}
""", "i32.mul", b"60\n", 0),
    "sum of a local and a literal": ("""fn main() -> i32 {
    let a: i32 = 10;
    let i: i32 = 0;
    let s: i32 = 0;
    while i < 4 {
        s = s + (a + 7);
        i = i + 1;
    }
    print(s);
    return 0;
}
""", "i32.add", b"68\n", 2),  # the running total and the step stay in the loop
    "nested, invariant": ("""fn main() -> i32 {
    let a: i32 = 2;
    let b: i32 = 5;
    let i: i32 = 0;
    let s: i32 = 0;
    while i < 3 {
        s = s + (a * b + 1) * 2;
        i = i + 1;
    }
    print(s);
    return 0;
}
""", "i32.mul", b"66\n", 0),
    "two invariants, the product": ("""fn main() -> i32 {
    let a: i32 = 3;
    let b: i32 = 4;
    let i: i32 = 0;
    let s: i32 = 0;
    while i < 5 {
        s = s + (a * b) + (a - b);
        i = i + 1;
    }
    print(s);
    return 0;
}
""", "i32.mul", b"55\n", 0),
    "two invariants, the difference": ("""fn main() -> i32 {
    let a: i32 = 3;
    let b: i32 = 4;
    let i: i32 = 0;
    let s: i32 = 0;
    while i < 5 {
        s = s + (a * b) + (a - b);
        i = i + 1;
    }
    print(s);
    return 0;
}
""", "i32.sub", b"55\n", 0),
    "three invariants, the product": ("""fn main() -> i32 {
    let a: i32 = 3;
    let b: i32 = 4;
    let i: i32 = 0;
    let s: i32 = 0;
    while i < 4 {
        s = s + (a * b) + (a - b) + (a * 5);
        i = i + 1;
    }
    print(s);
    return 0;
}
""", "i32.mul", b"104\n", 0),
    "three invariants, the difference": ("""fn main() -> i32 {
    let a: i32 = 3;
    let b: i32 = 4;
    let i: i32 = 0;
    let s: i32 = 0;
    while i < 4 {
        s = s + (a * b) + (a - b) + (a * 5);
        i = i + 1;
    }
    print(s);
    return 0;
}
""", "i32.sub", b"104\n", 0),
}

KEEP = {
    "a second expression the body invalidates": ("""fn main() -> i32 {
    let a: i32 = 3;
    let b: i32 = 4;
    let i: i32 = 0;
    let s: i32 = 0;
    while i < 5 {
        s = s + (a * b) + (b * 2);
        b = b + 1;
        i = i + 1;
    }
    print(s);
    return 0;
}
""", "i32.mul", b"150\n"),
    "reads the loop variable": ("""fn main() -> i32 {
    let i: i32 = 0;
    let s: i32 = 0;
    while i < 5 {
        s = s + i * 3;
        i = i + 1;
    }
    print(s);
    return 0;
}
""", "i32.mul", b"30\n"),
    "division by a local": ("""fn main() -> i32 {
    let d: i32 = 2;
    let i: i32 = 0;
    let s: i32 = 0;
    while i < 4 {
        s = s + 100 / d;
        i = i + 1;
    }
    print(s);
    return 0;
}
""", "i32.div_s", b"200\n"),
    "array read": ("""fn main() -> i32 {
    let i: i32 = 0;
    let s: i32 = 0;
    array a: i32[4];
    a[0] = 5;
    a[1] = 6;
    a[2] = 7;
    a[3] = 8;
    while i < 4 {
        s = s + a[i] + a[0];
        i = i + 1;
    }
    print(s);
    return 0;
}
""", None, b"46\n"),
}


def run(cmd, src, timeout=60):
    p = subprocess.run(cmd, input=src.encode(), capture_output=True, timeout=timeout)
    return p.returncode, p.stdout, p.stderr


def loop_bodies(module):
    """the text of every loop body in the printed module, outermost last"""
    open("/tmp/hoist.wasm", "wb").write(module)
    text = subprocess.run(["wasm-tools", "print", "/tmp/hoist.wasm"], capture_output=True).stdout.decode("utf-8", "replace")
    bodies = []
    stack = []
    for line in text.split("\n"):
        stripped = line.strip()
        if stripped.startswith("loop"):
            stack.append([])
        elif stripped == "end" and stack:
            bodies.append("\n".join(stack.pop()))
        elif stack:
            stack[-1].append(stripped)
    return text, bodies


def inside(bodies, needle):
    # the last loop body in the module is the one in main: the helpers come first in the code
    # section, and one of them (print_int) has a loop of its own
    return bodies[-1].count(needle) if bodies else 0


def outside(text, bodies, needle):
    return text.count(needle) - sum(b.count(needle) for b in bodies)


bad = 0
n = 0


def check(label, ok, detail=""):
    global bad
    if not ok:
        bad += 1
        print("FAIL %s %s" % (label, detail))


def validate(module):
    open("/tmp/hoist_valid.wasm", "wb").write(module)
    return subprocess.run(["wasm-tools", "validate", "/tmp/hoist_valid.wasm"], capture_output=True).returncode == 0


for name, (src, opcode, want, keeps) in HOIST.items():
    n += 1
    before = bad
    rd, od, _ = run(D, src)
    rp, op, ep = run(PY, src)
    check(name, rd == 0 and rp == 0, "rejected: wasmtime %d %r, python %d %r" % (rd, od[:60], rp, ep[:60]))
    if rd != 0:
        continue
    check(name, od == op, "D and the Python reference differ (%d and %d bytes)" % (len(od), len(op)))
    check(name, validate(od), "the module does not validate")
    text, bodies = loop_bodies(od)
    check(name, inside(bodies, opcode) == keeps, "%s appears %d times in the loop body, wanted %d"
          % (opcode, inside(bodies, opcode), keeps))
    check(name, outside(text, bodies, opcode) >= 1, "%s never appears outside the loop body" % opcode)
    open("/tmp/hoist_run.wasm", "wb").write(od)
    out = subprocess.run(["wasmtime", "run", "/tmp/hoist_run.wasm"], capture_output=True).stdout
    check(name, out == want, "output %r, wanted %r" % (out, want))
    rn, on, _ = run(NODE, src)
    check(name, on == od, "Node gives different bytes")
    if bad == before:
        print("ok   hoist %-26s %5d bytes, %s moved out of the loop" % (name, len(od), opcode))

for name, (src, opcode, want) in KEEP.items():
    n += 1
    before = bad
    rd, od, _ = run(D, src)
    rp, op, ep = run(PY, src)
    if opcode is None:
        # a program both compilers must reject, with the same message (SPEC 5: D prints then traps)
        first = od.decode("latin-1").split("\n")[0].strip()
        check(name, rd != 0 and rp != 0, "accepted: wasmtime %d, python %d" % (rd, rp))
        said = (op or ep).decode("latin-1").split("\n")[0].strip()
        check(name, first != "" and first in said, "D said %r, python said %r" % (first, said))
        if bad == before:
            print("ok   keep  %-26s rejected by both: %s" % (name, first))
        continue
    check(name, rd == 0 and rp == 0, "rejected: wasmtime %d, python %d" % (rd, rp))
    if rd != 0:
        continue
    check(name, od == op, "D and the Python reference differ (%d and %d bytes)" % (len(od), len(op)))
    check(name, validate(od), "the module does not validate")
    open("/tmp/hoist_run.wasm", "wb").write(od)
    out = subprocess.run(["wasmtime", "run", "/tmp/hoist_run.wasm"], capture_output=True).stdout
    check(name, out == want, "output %r, wanted %r" % (out, want))
    if opcode is not None:
        text, bodies = loop_bodies(od)
        check(name, inside(bodies, opcode) >= 1, "%s left the loop body but must not move" % opcode)
    if bad == before:
        print("ok   keep  %-26s %5d bytes, nothing hoisted" % (name, len(od)))

print("hoist: %d cases, %d failures" % (n, bad))
sys.exit(1 if bad else 0)
