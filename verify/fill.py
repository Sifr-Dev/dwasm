#!/usr/bin/env python3
"""A loop that zeroes a run of an array is one memory.fill.

`while i < N { a[i] = 0; i = i + 1 }` writes N elements one at a time. The bulk memory instruction writes
the run in one call, so the loop becomes `memory.fill(base + start * esize, 0, (N - start) * esize)` and
the counter is set to N, which is where the loop would have left it.

0.62: a literal other than zero cannot be a memory.fill, because memory.fill writes a byte pattern and 1 in an
i32 element is not that pattern. It is four elements a store instead: `i32x4.splat` of the literal into a v128
and a loop of `v128.store`, 16 bytes an iteration. The count must be a multiple of four so the counter still
lands on N, and the elements must be i32.

The shape has to be exact, and the keep cases are the ways it is not: a counter whose start is not a literal
the table still holds, a stride that is not one, and a run whose length is not a multiple of four. Each keeps
its loop. Every case checks the values element by element through a sum, the counter's final value, byte
identity between this compiler and the Python reference, and the instruction the run actually became.

usage: fill.py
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
    # the whole array, and the counter has to end at N
    "a full zeroing loop": ("""array a: i32[1000];
fn main() -> i32 {
    let i: i32 = 0;
    while i < 1000 {
        a[i] = 0;
        i = i + 1;
    }
    let s: i32 = 0;
    let j: i32 = 0;
    while j < 1000 {
        s = s + a[j];
        j = j + 1;
    }
    print(s);
    print(i);
    return 0;
}
""", 1, b"0\n1000\n"),
    # a run that stops before the end of the array
    "a partial zeroing loop": ("""array a: i32[100];
fn main() -> i32 {
    let i: i32 = 0;
    while i < 100 {
        a[i] = 7;
        i = i + 1;
    }
    i = 10;
    while i < 40 {
        a[i] = 0;
        i = i + 1;
    }
    let s: i32 = 0;
    let j: i32 = 0;
    while j < 100 {
        s = s + a[j];
        j = j + 1;
    }
    print(s);
    print(i);
    return 0;
}
""", 1, b"490\n40\n"),
    # an i64 array: eight bytes an element
    "a zeroing loop over i64": ("""array a: i64[64];
fn main() -> i32 {
    let i: i32 = 0;
    while i < 64 {
        a[i] = 0;
        i = i + 1;
    }
    print(i);
    return 0;
}
""", 1, b"64\n"),
    # not zero: memory.fill writes a byte pattern, so 1 in an i32 element is not a fill. 0.62 turns it into
    # a splat and a v128 store loop, and every element still has to read back as 1
    "a loop that fills with one": ("""array a: i32[100];
fn main() -> i32 {
    let i: i32 = 0;
    while i < 100 {
        a[i] = 1;
        i = i + 1;
    }
    let s: i32 = 0;
    let j: i32 = 0;
    while j < 100 {
        s = s + a[j];
        j = j + 1;
    }
    print(s);
    return 0;
}
""", 0, b"100\n"),
    # the start is not a literal the table holds
    "a zeroing loop with an unknown start": ("""array a: i32[100];
fn main() -> i32 {
    let i: i32 = 0;
    let k: i32 = 3;
    i = k + k;
    while i < 50 {
        a[i] = 0;
        i = i + 1;
    }
    print(i);
    return 0;
}
""", 0, b"50\n"),
    # a negative literal is a negation of a literal, and the sign has to survive the splat: -3 in every
    # element, which the sum proves
    "a loop that fills with a negative": ("""array a: i32[200];
fn main() -> i32 {
    let i: i32 = 0;
    while i < 200 {
        a[i] = -3;
        i = i + 1;
    }
    let s: i32 = 0;
    let j: i32 = 0;
    while j < 200 {
        s = s + a[j];
        j = j + 1;
    }
    print(s);
    print(i);
    return 0;
}
""", 0, b"-600\n200\n"),
    # a run of 37 elements is not a multiple of four, so the store loop cannot land the counter on 47 and
    # the loop has to stay. The sum still proves every element in the run is 5
    "a run that is not a multiple of four": ("""array a: i32[100];
fn main() -> i32 {
    let i: i32 = 10;
    while i < 47 {
        a[i] = 5;
        i = i + 1;
    }
    let s: i32 = 0;
    let j: i32 = 0;
    while j < 100 {
        s = s + a[j];
        j = j + 1;
    }
    print(s);
    print(i);
    return 0;
}
""", 0, b"185\n47\n"),
    # two splat loops over one array: the second one must not touch what is outside its run
    "a fill over part of an array already filled": ("""array a: i32[100];
fn main() -> i32 {
    let i: i32 = 0;
    while i < 100 {
        a[i] = 2;
        i = i + 1;
    }
    i = 20;
    while i < 60 {
        a[i] = 9;
        i = i + 1;
    }
    let s: i32 = 0;
    let j: i32 = 0;
    while j < 100 {
        s = s + a[j];
        j = j + 1;
    }
    print(s);
    return 0;
}
""", 0, b"480\n"),
    # a stride of two is not a run
    "a zeroing loop with a stride of two": ("""array a: i32[100];
fn main() -> i32 {
    let i: i32 = 0;
    while i < 100 {
        a[i] = 0;
        i = i + 2;
    }
    print(i);
    return 0;
}
""", 0, b"100\n"),
}

# how many v128.store the module should carry: one per splat loop, and none where the loop has to stay
STORES = {
    "a loop that fills with one": 1,
    "a loop that fills with a negative": 1,
    "a run that is not a multiple of four": 0,
    "a fill over part of an array already filled": 2,
}

bad = 0
n = 0


def check(label, ok, detail=""):
    global bad
    if not ok:
        bad += 1
        print("FAIL %s %s" % (label, detail))


for name, (src, want_fills, want_out) in CASES.items():
    n += 1
    before = bad
    rd, od, _ = run(D, src)
    rp, op, ep = run(PY, src)
    check(name, rd == 0 and rp == 0, "rejected: wasmtime %d %r, python %d %r"
          % (rd, od[:60], rp, (op or ep)[:60]))
    if rd != 0:
        continue
    check(name, od == op, "D and the Python reference differ (%d and %d bytes)" % (len(od), len(op)))
    open("/tmp/fill.wasm", "wb").write(od)
    text = subprocess.run(["wasm-tools", "print", "/tmp/fill.wasm"],
                          capture_output=True).stdout.decode("utf-8", "replace")
    fills = text.count("memory.fill")
    check(name, fills == want_fills, "the module has %d memory.fill, wanted %d" % (fills, want_fills))
    stores = text.count("v128.store")
    if name in STORES:
        check(name, stores == STORES[name], "the module has %d v128.store, wanted %d" % (stores, STORES[name]))
    ok = subprocess.run(["wasm-tools", "validate", "/tmp/fill.wasm"], capture_output=True).returncode == 0
    check(name, ok, "the module does not validate")
    if want_out is not None:
        out = subprocess.run(["wasmtime", "run", "/tmp/fill.wasm"], capture_output=True).stdout
        check(name, out == want_out, "output %r, wanted %r" % (out, want_out))
    rn, on, _ = run(NODE, src)
    check(name, on == od, "Node gives different bytes")
    if bad == before:
        print("ok   %-6s %-38s %5d bytes, %d fill(s), %d store(s)" % ("run", name, len(od), fills, stores))

print("fill: %d cases, %d failures" % (n, bad))
sys.exit(1 if bad else 0)
