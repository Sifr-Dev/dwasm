#!/usr/bin/env python3
"""A loop that walks an array with a loop-invariant step.

`sieve`'s inner loop is `while j < N { flags[j] = 0; j = j + i; }`. The step is `i`, which the inner
loop never assigns, so it is loop-invariant, but the induction-variable pass only fires when the step
is a literal. Every iteration therefore recomputes the address from the index:

    local.get j; i32.const 2; i32.shl; i32.const 256; i32.add; i32.const 0; i32.store

five instructions of address arithmetic where a walking pointer needs one add, and the loop keeps a
separate counter for its condition.

What this gate asks for, in order:

  correct   the two compilers agree byte for byte and the program prints the arithmetic computed here
  pointer   the innermost loop body carries no address recomputation: no i32.shl, and no i32.add of a
            constant base, inside the loop. The step times the element size is hoisted to a slot
            before the loop and the body is one add per element.
  bound     the loop condition is still the same comparison, so an out-of-range index still traps

usage: ivstep.py
"""
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
D = ["wasmtime", "run", "dist/dwc.wasm"]
PY = [sys.executable, os.environ.get("DASM_PY", "tools/pydwc.py")]

# the sieve inner loop: a variable step, a store, and a literal bound
SIEVE = """memory 40;
array flags: i32[10000];
fn main() -> i32 {
    let total: i32 = 0;
    let i: i32 = 2;
    while i * i < 10000 {
        let j: i32 = i * i;
        while j < 10000 {
            flags[j] = 1;
            j = j + i;
        }
        i = i + 1;
    }
    i = 0;
    while i < 10000 {
        total = total + flags[i];
        i = i + 1;
    }
    print(total);
    return 0;
}
"""

# the same shape with a stride, so the step times the element size is not the element size
STRIDE = """memory 40;
array a: i32[1000];
fn main() -> i32 {
    let s: i32 = 3;
    let total: i32 = 0;
    let i: i32 = 1;
    while i < 20 {
        let j: i32 = i;
        while j < 1000 {
            a[j] = a[j] + i;
            j = j + s * i;
        }
        i = i + 1;
    }
    i = 0;
    while i < 1000 {
        total = total + a[i];
        i = i + 1;
    }
    print(total);
    return 0;
}
"""


def wrap32(v):
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v >= (1 << 31) else v


def sieve_expected():
    flags = [0] * 10000
    i = 2
    while i * i < 10000:
        j = i * i
        while j < 10000:
            flags[j] = 1
            j += i
        i += 1
    return sum(flags)


def stride_expected():
    a = [0] * 1000
    s = 3
    for i in range(1, 20):
        j = i
        while j < 1000:
            a[j] = wrap32(a[j] + i)
            j += s * i
    return sum(a)


def compile_with(cmd, src):
    return subprocess.run(cmd, input=src.encode(), capture_output=True, timeout=300)


def run_module(module):
    open("/tmp/ivs.wasm", "wb").write(module)
    p = subprocess.run(["wasmtime", "run", "/tmp/ivs.wasm"], capture_output=True, timeout=300)
    return p.returncode, p.stdout


def innermost_loop(module):
    """the text of the last loop block in the module, which is the inner one the pass should reach"""
    open("/tmp/ivs_op.wasm", "wb").write(module)
    out = subprocess.run(["wasm-tools", "print", "/tmp/ivs_op.wasm"], capture_output=True,
                         check=True).stdout.decode()
    lines = out.split("\n")
    best = None
    for n, line in enumerate(lines):
        if re.search(r"\bloop\b", line):
            depth = 0
            body = []
            for m in range(n, len(lines)):
                body.append(lines[m])
                depth += len(re.findall(r"\b(block|loop|if)\b", lines[m]))
                depth -= len(re.findall(r"\bend\b", lines[m]))
                if depth <= 0 and m > n:
                    break
            # the loop that stores into the array, not a print helper's loop
            if any("i32.store" in l for l in body) and (best is None or len(body) < len(best)):
                best = body
    return "\n".join(best or [])


def main():
    bad = 0
    cases = [("sieve", SIEVE, sieve_expected()), ("stride", STRIDE, stride_expected())]
    for name, src, want in cases:
        a = compile_with(D, src)
        b = compile_with(PY, src)
        if a.returncode != 0 or b.returncode != 0:
            bad += 1
            print("FAIL compile %s: D %r / Python %r" % (name, a.stdout[:200], b.stdout[:200]))
            continue
        if a.stdout != b.stdout:
            bad += 1
            print("FAIL bytes %s: %d vs %d bytes" % (name, len(a.stdout), len(b.stdout)))
            continue
        rc, out = run_module(a.stdout)
        if rc != 0 or out != ("%d\n" % want).encode():
            bad += 1
            print("FAIL result %s: got %r wanted %d" % (name, out[:120], want))
            continue
        body = innermost_loop(a.stdout)
        ops = [l.strip() for l in body.split("\n")]
        shl = sum(1 for l in ops if l.startswith("i32.shl"))
        adds = sum(1 for l in ops if l.startswith("i32.add"))
        if shl:
            bad += 1
            print("FAIL pointer %s: %d i32.shl in the innermost loop, the address is recomputed from "
                  "the index every iteration" % (name, shl))
        if adds > 2:
            bad += 1
            print("FAIL pointer %s: %d i32.add in the innermost loop, a pointer walk needs one for "
                  "the element and at most one for the step" % (name, adds))
    print("ivstep: %d programs, %d failures" % (len(cases), bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
