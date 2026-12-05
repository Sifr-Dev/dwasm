#!/usr/bin/env python3
"""A chain of `x == literal` comparisons on one name is one br_table.

`switch x { case 0 { ... } case 1 { ... } else { ... } }` is the chain it means,
`if x == 0 { ... } else { if x == 1 { ... } else { ... } }`, and when at least three labels fit a table of
64 slots or fewer and no more than four times the number of cases, the chain becomes one `br_table`: a hole
in the table goes to the else part, and a chain with no else part leaves the switch. Anything else stays a
chain, which is the same program.

The keep cases are the shapes that stay chains: two cases, labels too far apart for a table, and an
`else if` written without braces. Every case must print the value the source says, on both compilers, and
the two compilers must agree byte for byte.

usage: switch.py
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
    # four labels in a loop, three of them named and the rest to the else part
    "a dense switch in a loop": ("""fn main() -> i32 {
    let x: i32 = 0;
    let acc: i32 = 0;
    while x < 8 {
        switch x {
            case 0 { acc = acc + 1; }
            case 1 { acc = acc + 10; }
            case 2 { acc = acc + 100; }
            else { acc = acc + 1000; }
        }
        x = x + 1;
    }
    print(acc);
    return 0;
}
""", 1, b"5111\n"),
    # a hole: label 2 is missing, so the table sends it to the else part
    "a table with a hole": ("""fn main() -> i32 {
    let x: i32 = 0;
    let acc: i32 = 0;
    while x < 6 {
        switch x {
            case 0 { acc = acc + 1; }
            case 1 { acc = acc + 2; }
            case 3 { acc = acc + 4; }
            case 4 { acc = acc + 8; }
            else { acc = acc + 16; }
        }
        x = x + 1;
    }
    print(acc);
    return 0;
}
""", 1, b"47\n"),
    # no else part: a value with no case leaves the switch and nothing runs
    "a switch with no else part": ("""fn main() -> i32 {
    let x: i32 = 0;
    let acc: i32 = 0;
    while x < 6 {
        switch x {
            case 0 { acc = acc + 1; }
            case 1 { acc = acc + 2; }
            case 2 { acc = acc + 3; }
        }
        x = x + 1;
    }
    print(acc);
    return 0;
}
""", 1, b"6\n"),
    # the labels do not start at zero, so the subject needs the subtraction
    "labels that do not start at zero": ("""fn main() -> i32 {
    let x: i32 = 9;
    let acc: i32 = 0;
    while x < 14 {
        switch x {
            case 10 { acc = acc + 1; }
            case 11 { acc = acc + 2; }
            case 12 { acc = acc + 4; }
        }
        x = x + 1;
    }
    print(acc);
    return 0;
}
""", 1, b"7\n"),
    # nested inside a loop and a branch
    "a switch inside an if inside a loop": ("""fn main() -> i32 {
    let x: i32 = 0;
    let acc: i32 = 0;
    while x < 4 {
        if x >= 0 {
            switch x {
                case 0 { acc = acc + 1; }
                case 1 { acc = acc + 2; }
                case 2 { acc = acc + 4; }
                case 3 { acc = acc + 8; }
            }
        }
        x = x + 1;
    }
    print(acc);
    return 0;
}
""", 1, b"15\n"),
    # a let inside a case body: the local has to be numbered the same on both sides
    "a let inside a case body": ("""fn main() -> i32 {
    let x: i32 = 0;
    let acc: i32 = 0;
    while x < 4 {
        switch x {
            case 0 { let t: i32 = 5; acc = acc + t; }
            case 1 { let u: i32 = 6; acc = acc + u; }
            case 2 { acc = acc + 7; }
            else { acc = acc + 8; }
        }
        x = x + 1;
    }
    print(acc);
    return 0;
}
""", 1, b"26\n"),
    # two cases are not worth a table
    "two cases stay a chain": ("""fn main() -> i32 {
    let x: i32 = 1;
    let acc: i32 = 0;
    switch x {
        case 0 { acc = 1; }
        case 1 { acc = 2; }
    }
    print(acc);
    return 0;
}
""", 0, b"2\n"),
    # a hundred slots for three cases is not worth a table
    "labels too far apart stay a chain": ("""fn main() -> i32 {
    let x: i32 = 100;
    let acc: i32 = 0;
    switch x {
        case 0 { acc = 1; }
        case 1 { acc = 2; }
        case 100 { acc = 3; }
    }
    print(acc);
    return 0;
}
""", 0, b"3\n"),
    # an `else if` written without braces is not this shape
    "an unbraced else if stays a chain": ("""fn main() -> i32 {
    let x: i32 = 2;
    let acc: i32 = 0;
    if x == 0 { acc = 1; } else if x == 1 { acc = 2; } else if x == 2 { acc = 3; } else { acc = 4; }
    print(acc);
    return 0;
}
""", 0, b"3\n"),
}

REJECT = {
    # the subject has to be a name: the chain reads it once per case it tests
    "a literal subject": """fn main() -> i32 {
    let acc: i32 = 0;
    switch 2 {
        case 1 { acc = 5; }
        case 2 { acc = 7; }
        case 3 { acc = 9; }
    }
    return 0;
}
""",
    "a duplicate label": """fn main() -> i32 {
    let x: i32 = 0;
    switch x {
        case 0 { }
        case 0 { }
        case 1 { }
    }
    return 0;
}
""",
    "no case at all": """fn main() -> i32 {
    let x: i32 = 0;
    switch x {
        else { print(1); }
    }
    return 0;
}
""",
    "a negative label": """fn main() -> i32 {
    let x: i32 = 0;
    switch x {
        case 0 { }
        case 1 { }
        case 2 { }
        case -1 { }
    }
    return 0;
}
""",
    "a case without a body": """fn main() -> i32 {
    let x: i32 = 0;
    switch x {
        case 0
        case 1 { }
        case 2 { }
    }
    return 0;
}
""",
    "an unclosed switch": """fn main() -> i32 {
    let x: i32 = 0;
    switch x {
        case 0 { }
        case 1 { }
        case 2 { }
    return 0;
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


for name, (src, want_table, want_out) in CASES.items():
    n += 1
    before = bad
    rd, od, _ = run(D, src)
    rp, op, ep = run(PY, src)
    check(name, rd == 0 and rp == 0, "rejected: wasmtime %d %r, python %d %r"
          % (rd, od[:80], rp, (op or ep)[:80]))
    if rd != 0:
        continue
    check(name, od == op, "D and the Python reference differ (%d and %d bytes)" % (len(od), len(op)))
    open("/tmp/switch.wasm", "wb").write(od)
    text = subprocess.run(["wasm-tools", "print", "/tmp/switch.wasm"],
                          capture_output=True).stdout.decode("utf-8", "replace")
    tables = text.count("br_table")
    check(name, (tables > 0) == (want_table == 1),
          "the module has %d br_table, wanted %s" % (tables, "one" if want_table else "none"))
    ok = subprocess.run(["wasm-tools", "validate", "/tmp/switch.wasm"], capture_output=True).returncode == 0
    check(name, ok, "the module does not validate")
    out = subprocess.run(["wasmtime", "run", "/tmp/switch.wasm"], capture_output=True).stdout
    check(name, out == want_out, "output %r, wanted %r" % (out, want_out))
    rn, on, _ = run(NODE, src)
    check(name, on == od, "Node gives different bytes")
    if bad == before:
        print("ok   %-6s %-42s %5d bytes, %d table(s)" % ("run", name, len(od), tables))

for name, src in REJECT.items():
    n += 1
    before = bad
    rd, od, ed = run(D, src)
    rp, op, ep = run(PY, src)
    check(name, rd != 0, "the D compiler accepted it")
    check(name, rp != 0, "the Python compiler accepted it")
    check(name, od.strip() != b"", "the D compiler rejected it with an empty message")
    if bad == before:
        print("ok   %-6s %-42s %s" % ("reject", name, od.strip().split(b"\n")[0].decode("utf-8", "replace")[:60]))

print("switch: %d cases, %d failures" % (n, bad))
sys.exit(1 if bad else 0)
