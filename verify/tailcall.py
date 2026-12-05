#!/usr/bin/env python3
"""`return f(...)` where f has this function's result types is one return_call.

The tail call is the wasm tail-call extension: the callee reuses the caller's frame, so a loop written
as a recursive call runs in constant stack. The mark is only set when the callee is a user function
whose result types are exactly the caller's, so `return f(n - 1) + 1` stays a call and a return.

Every case must print the value the source says, on both compilers, the module must validate, and the
two compilers must agree byte for byte. The fire cases must show `return_call` in the printed module
and the keep cases must not.

usage: tailcall.py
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


def run(cmd, src, timeout=120):
    r = subprocess.run(cmd, input=src.encode(), capture_output=True, timeout=timeout)
    return r.returncode, r.stdout, r.stderr


CASES = {
    # a loop written as a recursive call: 200000 frames if it were a real call
    "a tail-recursive countdown": ("""fn count(n: i32, acc: i32) -> i32 {
    if n == 0 {
        return acc;
    }
    return count(n - 1, acc + n);
}

fn main() -> i32 {
    print(count(60000, 0));
    return 0;
}
""", 1, b"1800030000\n"),
    # a void tail call
    "a void tail call": ("""fn b(n: i32) {
    print(n);
}

fn a(n: i32) {
    return b(n + 1);
}

fn main() -> i32 {
    a(41);
    return 0;
}
""", 1, b"42\n"),
    # two functions calling each other, which is where a frame per call would grow
    "mutual tail calls": ("""fn odd(n: i32) -> i32 {
    if n == 0 {
        return 0;
    }
    return even(n - 1);
}

fn even(n: i32) -> i32 {
    if n == 0 {
        return 1;
    }
    return odd(n - 1);
}

fn main() -> i32 {
    print(even(100000));
    print(odd(100001));
    return 0;
}
""", 1, b"1\n1\n"),
    # the call is not in tail position, so it stays a call and a return
    "a call that is not in tail position": ("""fn f(n: i32) -> i32 {
    if n == 0 {
        return 0;
    }
    return f(n - 1) + 1;
}

fn main() -> i32 {
    print(f(100));
    return 0;
}
""", 0, b"100\n"),
    # a plain call statement is not a return
    "a call statement": ("""fn g(n: i32) -> i32 {
    return n + 1;
}

fn main() -> i32 {
    g(5);
    print(g(6));
    return 0;
}
""", 0, b"7\n"),
}

bad = 0
n = 0


def check(label, ok, detail=""):
    global bad
    if not ok:
        bad += 1
        print("FAIL %s %s" % (label, detail))


for name, (src, want_tail, want_out) in CASES.items():
    n += 1
    before = bad
    rd, od, ed = run(D, src)
    rp, op, ep = run(PY, src)
    check(name, rd == 0 and rp == 0, "rejected: wasmtime %d %r, python %d %r"
          % (rd, od[:80], rp, (op or ep)[:120]))
    if rd != 0:
        continue
    check(name, od == op, "D and the Python reference differ (%d and %d bytes)" % (len(od), len(op)))
    open("/tmp/tailcall.wasm", "wb").write(od)
    text = subprocess.run(["wasm-tools", "print", "/tmp/tailcall.wasm"],
                          capture_output=True).stdout.decode("utf-8", "replace")
    tails = text.count("return_call")
    check(name, (tails > 0) == (want_tail == 1),
          "the module has %d return_call, wanted %s" % (tails, "one or more" if want_tail else "none"))
    ok = subprocess.run(["wasm-tools", "validate", "/tmp/tailcall.wasm"], capture_output=True).returncode == 0
    check(name, ok, "the module does not validate")
    out = subprocess.run(["wasmtime", "run", "/tmp/tailcall.wasm"], capture_output=True).stdout
    check(name, out == want_out, "output %r, wanted %r" % (out[:60], want_out))
    rn, on, _ = run(NODE, src)
    check(name, on == od, "Node gives different bytes")
    if bad == before:
        print("ok   %-6s %-38s %5d bytes, %d tail call(s)" % ("run", name, len(od), tails))

# the same loop without the tail call has to run out of stack, which is what the tail call buys
deep = """fn count(n: i32, acc: i32) -> i32 {
    if n == 0 {
        return acc;
    }
    return 0 + count(n - 1, acc);
}

fn main() -> i32 {
    print(count(200000, 0));
    return 0;
}
"""
n += 1
rd, od, _ = run(D, deep)
runs = subprocess.run(["wasmtime", "run", "/tmp/tailcall.wasm"], capture_output=True)
open("/tmp/taildeep.wasm", "wb").write(od)
deep_out = subprocess.run(["wasmtime", "run", "/tmp/taildeep.wasm"], capture_output=True)
check("a 200000-deep plain call overflows the stack", rd == 0 and deep_out.returncode != 0,
      "the plain recursive version returned %r" % deep_out.stdout[:60])
if deep_out.returncode != 0:
    print("ok   %-6s %-38s traps without the tail call" % ("run", "the same loop without the tail call"))

print("%d cases, %d failures" % (n, bad))
sys.exit(1 if bad else 0)
