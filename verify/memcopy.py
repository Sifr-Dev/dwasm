#!/usr/bin/env python3
"""A loop that copies one run of an array into another is one memory.copy.

`while i < N { b[i] = a[i]; i = i + 1 }` moves N elements one at a time. The bulk memory instruction moves
the run in one call, so the loop becomes `memory.copy(b + start * esize, a + start * esize, (N - start) *
esize)` and the counter is set to N.

The keep cases are the shapes that are not a run: a stride that is not one, a source index offset from the
counter, and two arrays of different element sizes (a copy of bytes is not a conversion).

usage: memcopy.py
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
    # the whole array
    "a full copy loop": ("""array a: i32[1000];
array b: i32[1000];
fn main() -> i32 {
    let i: i32 = 0;
    while i < 1000 {
        a[i] = i;
        i = i + 1;
    }
    i = 0;
    while i < 1000 {
        b[i] = a[i];
        i = i + 1;
    }
    let s: i32 = 0;
    let j: i32 = 0;
    while j < 1000 {
        s = s + b[j];
        j = j + 1;
    }
    print(s);
    print(i);
    return 0;
}
""", 1, b"499500\n1000\n"),
    # a run in the middle of both arrays
    "a partial copy loop": ("""array a: i32[100];
array b: i32[100];
fn main() -> i32 {
    let i: i32 = 0;
    while i < 100 {
        a[i] = i;
        b[i] = 0;
        i = i + 1;
    }
    i = 20;
    while i < 60 {
        b[i] = a[i];
        i = i + 1;
    }
    let s: i32 = 0;
    let j: i32 = 0;
    while j < 100 {
        s = s + b[j];
        j = j + 1;
    }
    print(s);
    print(i);
    return 0;
}
""", 1, b"1580\n60\n"),
    # eight bytes an element on both sides
    "a copy loop over i64": ("""array a: i64[64];
array b: i64[64];
fn main() -> i32 {
    let i: i32 = 0;
    while i < 64 {
        a[i] = i64(i) * 2;
        i = i + 1;
    }
    i = 0;
    while i < 64 {
        b[i] = a[i];
        i = i + 1;
    }
    let s: i32 = 0;
    s = i32(b[63]);
    print(s);
    return 0;
}
""", 1, b"126\n"),
    # a stride of two is not a run
    "a copy loop with a stride of two": ("""array a: i32[100];
array b: i32[100];
fn main() -> i32 {
    let i: i32 = 0;
    while i < 100 {
        a[i] = i;
        b[i] = 0;
        i = i + 1;
    }
    i = 0;
    while i < 100 {
        b[i] = a[i];
        i = i + 2;
    }
    print(b[50]);
    print(b[51]);
    return 0;
}
""", 0, b"50\n0\n"),
    # the source index is not the counter
    "a copy loop with an offset source": ("""array a: i32[100];
array b: i32[100];
fn main() -> i32 {
    let i: i32 = 0;
    while i < 100 {
        a[i] = i;
        b[i] = 0;
        i = i + 1;
    }
    i = 0;
    while i < 99 {
        b[i] = a[i + 1];
        i = i + 1;
    }
    print(b[0]);
    return 0;
}
""", 0, b"1\n"),
    # different element sizes: a byte copy is not a conversion
    "a copy loop between different element sizes": ("""array a: i32[100];
array b: i64[100];
fn main() -> i32 {
    let i: i32 = 0;
    while i < 100 {
        a[i] = i;
        i = i + 1;
    }
    i = 0;
    while i < 100 {
        b[i] = i64(a[i]);
        i = i + 1;
    }
    print(i32(b[99]));
    return 0;
}
""", 0, b"99\n"),
}

bad = 0
n = 0


def check(label, ok, detail=""):
    global bad
    if not ok:
        bad += 1
        print("FAIL %s %s" % (label, detail))



def main():
    global n
    for name, (src, want_copies, want_out) in CASES.items():
        n += 1
        before = bad
        rd, od, _ = run(D, src)
        rp, op, ep = run(PY, src)
        check(name, rd == 0 and rp == 0, "rejected: wasmtime %d %r, python %d %r"
              % (rd, od[:60], rp, (op or ep)[:60]))
        if rd != 0:
            continue
        check(name, od == op, "D and the Python reference differ (%d and %d bytes)" % (len(od), len(op)))
        open("/tmp/copy.wasm", "wb").write(od)
        text = subprocess.run(["wasm-tools", "print", "/tmp/copy.wasm"],
                              capture_output=True).stdout.decode("utf-8", "replace")
        copies = text.count("memory.copy")
        check(name, copies == want_copies, "the module has %d memory.copy, wanted %d" % (copies, want_copies))
        ok = subprocess.run(["wasm-tools", "validate", "/tmp/copy.wasm"], capture_output=True).returncode == 0
        check(name, ok, "the module does not validate")
        if want_out is not None:
            out = subprocess.run(["wasmtime", "run", "/tmp/copy.wasm"], capture_output=True).stdout
            check(name, out == want_out, "output %r, wanted %r" % (out, want_out))
        rn, on, _ = run(NODE, src)
        check(name, on == od, "Node gives different bytes")
        if bad == before:
            print("ok   %-6s %-38s %5d bytes, %d copy(s)" % ("run", name, len(od), copies))

    print("copy: %d cases, %d failures" % (n, bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
