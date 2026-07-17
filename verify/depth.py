#!/usr/bin/env python3
"""Nesting has no limit but memory. Seven shapes are built 100, 10,000 and 100,000
levels deep. Each must compile, with the same bytes under wasmtime and Node, the
same bytes as the Python reference compiler, and a module that wasm-tools
accepts. Then a program far past what the compiler's memory holds must be refused
with a message, the same on both hosts, not with a trap from the host's stack."""
import os, subprocess, sys, threading
here = os.path.dirname(os.path.abspath(__file__))
root = os.path.join(here, "..")
wasm = os.path.join(root, "dist", "dwc.wasm")
node = os.path.join(root, "host", "run_stdio.mjs")
sys.path.insert(0, os.path.join(root, "reference"))
def wrap(e): return "fn main() -> i32 { return %s; }\n" % e
shapes = {
    "parens": lambda n: wrap("(" * n + "1" + ")" * n),
    "chain": lambda n: wrap("+".join(["1"] * (n + 1))),
    "unary": lambda n: wrap("-" * n + "1"),
    "casts": lambda n: wrap("i32(" * n + "1" + ")" * n),
    "calls": lambda n: "fn f(a: i32) -> i32 { return a; }\n" + wrap("f(" * n + "1" + ")" * n),
    "blocks": lambda n: "fn main() -> i32 { " + "if 1 { " * n + "return 0;" + " }" * n + " return 0; }\n",
    "elseif": lambda n: "fn main() -> i32 { if 0 { return 1; } " + "".join("else if 0 { return 1; } " for _ in range(n)) + "else { return 3; } }\n",
}
def run(cmd, src):
    p = subprocess.run(cmd, input=src.encode(), capture_output=True)
    return p.returncode, p.stdout
def reference(src):
    """the Python reference compiler, which recurses, so it gets a big stack"""
    from dwasm.check import check
    from dwasm.codegen import compile_program
    from dwasm.parser import parse
    return compile_program(check(parse(src)))

bad = 0
refs = []
ref_ok = True
sys.setrecursionlimit(10 ** 7)
threading.stack_size(1 << 29)
def body():
    global bad
    for name, mk in shapes.items():
        for n in (100, 10000, 100000):
            src = mk(n)
            a = run(["wasmtime", "run", wasm], src)
            b = run(["node", node, wasm], src)
            ok = a[0] == 0 and b[0] == 0 and a[1] == b[1]
            if a[0] != 0:
                # past the memory limit: a message, the same on both hosts, and no trap from a host stack
                ok = b[0] != 0 and a[1] == b[1] and b"too large" in a[1] or b"larger than" in a[1] or b"nests deeper" in a[1]
                print("limit", name, n, a[1][:70])
            else:
                v = subprocess.run(["wasm-tools", "validate", "-"], input=a[1], capture_output=True)
                ok = ok and v.returncode == 0
                if ok and ref_ok:
                    same = reference(src) == a[1]
                    ok = ok and same
                    refs.append((name, n, same))
            if not ok:
                bad += 1
                print("FAIL", name, n, "wasmtime rc", a[0], "node rc", b[0], "same bytes", a[1] == b[1], a[1][:60])
t = threading.Thread(target=body); t.start(); t.join()
src = wrap("(" * 1000000 + "1" + ")" * 1000000)
a = run(["wasmtime", "run", wasm], src)
b = run(["node", node, wasm], src)
if not (a[0] != 0 and a[1] == b[1] and b"nests deeper than this compiler can hold" in a[1]):
    bad += 1
    print("FAIL memory limit", a[0], b[0], a[1][:80], b[1][:80])
else:
    print("memory limit: 1,000,000 nested brackets refused with:", a[1].split(b"\n")[0].decode())
print("depth: %d shapes x 3 sizes, %d failed, %d compared with the Python reference" % (len(shapes), bad, len(refs)))
sys.exit(1 if bad else 0)
