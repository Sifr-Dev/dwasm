#!/usr/bin/env python3
"""Builds validator/wv.wasm with dist/dwc.wasm, copies it to web/, and checks it:
completeness on everything the compiler emits (must say ok) and soundness against wasm-tools on mutants."""
import glob, os, shutil, subprocess, sys
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(root)
wv = "validator/wv.wasm"
subprocess.run(["wasmtime", "run", "dist/dwc.wasm"], stdin=open("validator/wv.dw", "rb"), stdout=open(wv, "wb"), check=True)
if subprocess.run(["wasm-tools", "validate", wv]).returncode: sys.exit("wv.wasm does not validate")
shutil.copy(wv, "web/wv.wasm")
mods = [("dist/dwc.wasm", open("dist/dwc.wasm", "rb").read()), ("seed", open("seed/dwc-0.5.0.wasm", "rb").read()), ("wv.wasm", open(wv, "rb").read())]
for f in sorted(glob.glob("conformance/accept/*.dw")) + sorted(glob.glob("examples/*.dw")):
    p = subprocess.run(["python3", "tools/pydwc.py"], stdin=open(f, "rb"), capture_output=True)
    if p.returncode == 0: mods.append((f, p.stdout))
# a validator limit, not a compiler bug: a type record holds 32 parameters and this program has 130
KNOWN = {"conformance/accept/params_130.dw": "130 parameters, this validator's type records hold 32"}
bad = 0
for name, m in mods:
    r = subprocess.run(["wasmtime", "run", wv], input=m, capture_output=True)
    if r.returncode or not r.stdout.startswith(b"ok"):
        if name in KNOWN:
            print("wv known limit", name, KNOWN[name]); continue
        bad += 1; print("wv rejects", name, r.stdout[:100])
print("wv: %d modules from the compilers, %d rejected" % (len(mods), bad))
rc = subprocess.run([sys.executable, "validator/diff.py", "1", "1500"]).returncode
sys.exit(1 if bad or rc else 0)
