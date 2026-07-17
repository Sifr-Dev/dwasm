#!/usr/bin/env python3
"""Struct limits and size. 1,024 statics (the array limit) compile, byte identical to Python and valid; 1,025 are refused by the D
compiler with a clear message; 100,000 field accesses over 500 functions are byte identical, valid, and run."""
import os, subprocess, sys
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); os.chdir(root); bad = 0
def both(src):
    return (subprocess.run(["wasmtime", "run", "dist/dwc.wasm"], input=src.encode(), capture_output=True),
            subprocess.run([sys.executable, "tools/pydwc.py"], input=src.encode(), capture_output=True))
def check(label, ok):
    global bad
    if not ok: bad += 1; print("FAIL", label)
def valid(b): return subprocess.run(["wasm-tools", "validate", "/dev/stdin"], input=b, capture_output=True).returncode == 0
n = 1024
src = "struct S { v: i32 }\n" + "".join("static s%d: S;\n" % i for i in range(n)) + "fn main() { s0.v = 3; s%d.v = 4; print(s0.v + s%d.v); }\n" % (n - 1, n - 1)
d, p = both(src)
check("1024 statics identical", d.returncode == 0 and d.stdout == p.stdout); check("1024 statics valid", d.returncode == 0 and valid(d.stdout))
d, p = both(src.replace("static s0: S;\n", "static s0: S;\nstatic extra: S;\n"))
check("1025 refused", d.returncode != 0 and b"too many arrays" in d.stdout)
fs = "".join("fn g%d() {\n" % i + "    p.x = p.x + 1;\n" * 100 + "}\n" for i in range(500))
src = "struct P { x: i32 }\nstatic p: P;\n" + fs + "fn main() { g0(); print(p.x); }\n"
d, p = both(src)
check("100k accesses identical", d.returncode == 0 and d.stdout == p.stdout); check("100k accesses valid", d.returncode == 0 and valid(d.stdout))
open("/tmp/structs_big.wasm", "wb").write(d.stdout)
check("100k accesses run", subprocess.run(["wasmtime", "run", "/tmp/structs_big.wasm"], capture_output=True).stdout == b"100\n")
print("structs_stress: %d failures" % bad); sys.exit(1 if bad else 0)
