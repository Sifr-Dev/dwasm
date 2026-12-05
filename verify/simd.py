#!/usr/bin/env python3
"""A stride-1 sum over an i32 array is an i32x4 reduction.

`while k < N { s = s + a[k]; k = k + 1 }` adds one element an iteration. With N a literal multiple of four
and k starting at a literal the table still holds, the loop adds four elements an iteration with
`v128.load` and `i32x4.add`, and sums the four lanes at the end. The loop keeps its top test, so a run of
zero iterations stays zero iterations, and the counter is set to N where the loop would have left it.

The keep cases are the shapes that are not that run: a bound that is not a multiple of four, a start that is
not a literal, an i64 array, a stride that is not one, and an accumulator that is the counter itself.

usage: simd.py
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


CASES = {
    # the whole array, from zero
    "a reduction over the whole array": ("""array a: i32[1000];
fn main() -> i32 {
    let k: i32 = 0;
    while k < 1000 {
        a[k] = k;
        k = k + 1;
    }
    let s: i32 = 0;
    k = 0;
    while k < 1000 {
        s = s + a[k];
        k = k + 1;
    }
    print(s);
    print(k);
    return 0;
}
""", 1, b"499500\n1000\n"),
    # a run in the middle of the array
    "a reduction over a run in the middle": ("""array a: i32[100];
fn main() -> i32 {
    let k: i32 = 0;
    while k < 100 {
        a[k] = k;
        k = k + 1;
    }
    let s: i32 = 0;
    k = 20;
    while k < 60 {
        s = s + a[k];
        k = k + 1;
    }
    print(s);
    print(k);
    return 0;
}
""", 1, b"1580\n60\n"),
    # an accumulator that does not start at zero
    "a reduction onto an accumulator that starts at five": ("""array a: i32[100];
fn main() -> i32 {
    let k: i32 = 0;
    while k < 100 {
        a[k] = k;
        k = k + 1;
    }
    let s: i32 = 5;
    k = 0;
    while k < 100 {
        s = s + a[k];
        k = k + 1;
    }
    print(s);
    return 0;
}
""", 1, b"4955\n"),
    # the second run starts where the first left the counter, so the literal has to survive the first loop
    "two reductions in a row": ("""array a: i32[200];
fn main() -> i32 {
    let k: i32 = 0;
    while k < 200 {
        a[k] = k;
        k = k + 1;
    }
    let s: i32 = 0;
    k = 0;
    while k < 100 {
        s = s + a[k];
        k = k + 1;
    }
    while k < 200 {
        s = s + a[k];
        k = k + 1;
    }
    print(s);
    print(k);
    return 0;
}
""", 1, b"19900\n200\n"),
    # four elements an iteration needs a bound that is a multiple of four
    "a bound that is not a multiple of four": ("""array a: i32[999];
fn main() -> i32 {
    let k: i32 = 0;
    while k < 999 {
        a[k] = 1;
        k = k + 1;
    }
    let s: i32 = 0;
    k = 0;
    while k < 999 {
        s = s + a[k];
        k = k + 1;
    }
    print(s);
    return 0;
}
""", 0, b"999\n"),
    # the start is not a literal the table holds
    "a start that is not a literal": ("""array a: i32[100];
fn main() -> i32 {
    let k: i32 = 0;
    while k < 100 {
        a[k] = k;
        k = k + 1;
    }
    let z: i32 = 0;
    let s: i32 = 0;
    k = z;
    while k < 100 {
        s = s + a[k];
        k = k + 1;
    }
    print(s);
    return 0;
}
""", 0, b"4950\n"),
    # eight bytes an element is not an i32x4 lane
    "a reduction over an i64 array": ("""array a: i64[64];
fn main() -> i32 {
    let k: i32 = 0;
    while k < 64 {
        a[k] = i64(k);
        k = k + 1;
    }
    let s: i64 = 0;
    k = 0;
    while k < 64 {
        s = s + a[k];
        k = k + 1;
    }
    print(i32(s));
    return 0;
}
""", 0, b"2016\n"),
    # a stride of two is not a run of the array
    "a stride of two": ("""array a: i32[100];
fn main() -> i32 {
    let k: i32 = 0;
    while k < 100 {
        a[k] = k;
        k = k + 1;
    }
    let s: i32 = 0;
    k = 0;
    while k < 100 {
        s = s + a[k];
        k = k + 2;
    }
    print(s);
    return 0;
}
""", 0, b"2450\n"),
    # the accumulator is the counter: the two stores at the end would collide
    "the accumulator is the counter": ("""array a: i32[100];
fn main() -> i32 {
    let k: i32 = 0;
    while k < 100 {
        a[k] = 1;
        k = k + 1;
    }
    k = 0;
    while k < 100 {
        k = k + a[k];
        k = k + 1;
    }
    print(k);
    return 0;
}
""", 0, b"100\n"),
}

bad = 0
n = 0


def check(label, ok, detail=""):
    global bad
    if not ok:
        bad += 1
        print("FAIL %s %s" % (label, detail))


for name, (src, want_simd, want_out) in CASES.items():
    n += 1
    before = bad
    rd, od, _ = run(D, src)
    rp, op, ep = run(PY, src)
    check(name, rd == 0 and rp == 0, "rejected: wasmtime %d %r, python %d %r"
          % (rd, od[:60], rp, (op or ep)[:60]))
    if rd != 0:
        continue
    check(name, od == op, "D and the Python reference differ (%d and %d bytes)" % (len(od), len(op)))
    open("/tmp/simd.wasm", "wb").write(od)
    text = subprocess.run(["wasm-tools", "print", "/tmp/simd.wasm"],
                          capture_output=True).stdout.decode("utf-8", "replace")
    lanes = text.count("i32x4.add")
    check(name, (lanes > 0) == (want_simd == 1),
          "the module has %d i32x4.add, wanted %s" % (lanes, "some" if want_simd else "none"))
    ok = subprocess.run(["wasm-tools", "validate", "/tmp/simd.wasm"], capture_output=True).returncode == 0
    check(name, ok, "the module does not validate")
    out = subprocess.run(["wasmtime", "run", "/tmp/simd.wasm"], capture_output=True).stdout
    check(name, out == want_out, "output %r, wanted %r" % (out, want_out))
    rn, on, _ = run(NODE, src)
    check(name, on == od, "Node gives different bytes")
    if bad == before:
        print("ok   %-6s %-42s %5d bytes, %d lane add(s)" % ("run", name, len(od), lanes))

print("simd: %d cases, %d failures" % (n, bad))
sys.exit(1 if bad else 0)
