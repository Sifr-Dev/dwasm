#!/usr/bin/env python3
"""Fills docs/PAPER.md.in from files in the tree and writes docs/PAPER.md. Fails if a placeholder has no value."""
import glob, json, os, re, statistics, subprocess, sys
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); os.chdir(root)
d = json.load(open("bench/raw/clean61.json")); L = d["raw_ms"]["large"]
med = lambda k: statistics.median(L[k])
dw, wt = med("dwasm current, wasmtime"), med("wasm-tools parse")
nm = len(re.findall(r'^ \("', open("conformance/mutate.py").read(), re.M))
lines = lambda files: sum(len(open(f, errors="replace").read().splitlines()) for f in files)
v = dict(
  VERSION=subprocess.run(["git", "describe", "--tags", "--abbrev=0"], capture_output=True, text=True).stdout.strip() or "unreleased",
  DWC="{:,}".format(os.path.getsize("dist/dwc.wasm")), SEED="{:,}".format(os.path.getsize("seed/dwc-0.5.0.wasm")), WV="{:,}".format(os.path.getsize("validator/wv.wasm")),
  SRCFILES=str(len(glob.glob("compiler/src/*.dw"))), SRCLINES="{:,}".format(lines(glob.glob("compiler/src/*.dw"))),
  PYLINES="{:,}".format(lines(glob.glob("reference/dwasm/*.py"))),
  NACC=str(len(glob.glob("conformance/accept/*.dw"))), NREJ=str(len(glob.glob("conformance/reject/*.dw"))), NMUT=str(nm),
  ROUNDS=str(d["rounds"]), DBYTES="{:,}".format(d["input"]["d_bytes"]),
  T_DW="%.2f" % dw, T_WT="%.2f" % wt, RATIO="%.2f" % (wt / dw), T_WAT="%.2f" % med("wat2wasm (wabt)"),
  T_ASC="{:,.0f}".format(statistics.median(json.load(open("bench/raw/run1.json"))["raw_ms"]["large"]["AssemblyScript asc -O0"])),
  OUT_D="{:,}".format(d["results"]["dwasm current, wasmtime"]["output_bytes"]), OUT_W="{:,}".format(d["results"]["wat2wasm (wabt)"]["output_bytes"]),
)
t = open("docs/PAPER.md.in").read()
for k, val in v.items(): t = t.replace("@%s@" % k, val)
left = re.findall(r"@[A-Z_0-9]+@", t)
if left: sys.exit("unfilled: %s" % left)
open("docs/PAPER.md", "w").write(t); print("docs/PAPER.md written;", ", ".join("%s=%s" % kv for kv in v.items()))
