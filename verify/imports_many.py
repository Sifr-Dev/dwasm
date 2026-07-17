#!/usr/bin/env python3
"""Many host imports. Function and helper indexes pass 127 (a two byte LEB128), which the small conformance cases never reach.
The 0.18 build had a bug here that only this test found: the print helpers had their call index patched in as one byte.
For N in a list: D and Python modules are byte identical, wasm-tools validates, wv accepts, and the program runs
under wasmtime with a generated host module and prints the right numbers. Then 14,000 imports and 14,000 functions
(byte identical, validates, wv accepts), and 16,000 + 16,000 is refused by the D compiler (limit 30,000)."""
import os, subprocess, sys, tempfile
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(root); tmp = tempfile.mkdtemp(); bad = 0
def both(src):
    d = subprocess.run(["wasmtime", "run", "dist/dwc.wasm"], input=src.encode(), capture_output=True)
    p = subprocess.run([sys.executable, "tools/pydwc.py"], input=src.encode(), capture_output=True)
    return d, p
def check(label, ok):
    global bad
    if not ok: bad += 1; print("FAIL", label)
for n in (1, 2, 125, 126, 127, 128, 129, 300, 2000):
    open(tmp + "/e.wat", "w").write("(module " + "".join('(func (export "h%d") (param i32) (result i32) local.get 0 i32.const %d i32.add)' % (i, i) for i in range(n)) + ")")
    subprocess.run(["wat2wasm", tmp + "/e.wat", "-o", tmp + "/e.wasm"], check=True)
    src = "\n".join(["import fn h%d(x: i32) -> i32;" % i for i in range(n)] + ["fn main() { print(h%d(1000)); print(i64(7) * 1000000000); print(q(2)); }\nfn q(a: i32) -> i32 { return a * 3 + h0(0); }" % (n - 1)]) + "\n"
    d, p = both(src)
    m = tmp + "/m.wasm"; open(m, "wb").write(d.stdout)
    check("n=%d identical" % n, d.returncode == 0 and d.stdout == p.stdout)
    check("n=%d validate" % n, subprocess.run(["wasm-tools", "validate", m], capture_output=True).returncode == 0)
    check("n=%d wv" % n, subprocess.run(["wasmtime", "run", "validator/wv.wasm"], stdin=open(m, "rb"), capture_output=True).stdout.startswith(b"ok"))
    r = subprocess.run(["wasmtime", "run", "--preload", "env=" + tmp + "/e.wasm", m], capture_output=True)
    check("n=%d output" % n, r.stdout.split() == [str(1000 + n - 1).encode(), b"7000000000", b"6"])
n = 14000
src = "\n".join(["import fn h%d(x: i32) -> i32;" % i if i % 3 else "import fn h%d(x: i64, y: f64);" % i for i in range(n)] + ["fn q%d(a: i32) -> i32 { return a + %d; }" % (i, i) for i in range(n)] + ["fn main() { print(q%d(1)); }" % (n - 1)]) + "\n"
d, p = both(src); m = tmp + "/big.wasm"; open(m, "wb").write(d.stdout)
check("14000 identical", d.returncode == 0 and d.stdout == p.stdout)
check("14000 validate", subprocess.run(["wasm-tools", "validate", m], capture_output=True).returncode == 0)
check("14000 wv", subprocess.run(["wasmtime", "run", "validator/wv.wasm"], stdin=open(m, "rb"), capture_output=True).stdout.startswith(b"ok"))
n = 16000
d, p = both("\n".join(["import fn h%d();" % i for i in range(n)] + ["fn q%d() {}" % i for i in range(n)] + ["fn main() {}"]) + "\n")
check("over the limit is refused", d.returncode != 0 and d.stdout.startswith(b"30001:"))
print("imports_many: %d failures" % bad); sys.exit(1 if bad else 0)
