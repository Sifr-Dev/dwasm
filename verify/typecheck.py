#!/usr/bin/env python3
"""Accepted and rejected program suite for the type checker.

Every file in typecheck/reject must fail with the message named on its first
line. Every file in typecheck/accept must compile, validate under wasm-tools and
print the output stored next to it. The compiler is given with --stdio
(default dist/dwc.wasm) under wasmtime, or Node with --node."""
import argparse, glob, os, subprocess, sys, tempfile

here = os.path.dirname(os.path.abspath(__file__))
ap = argparse.ArgumentParser()
ap.add_argument("--stdio", default=os.path.join(here, "..", "dist", "dwc.wasm"), help="compiler wasm (source on stdin, module on stdout)")
ap.add_argument("--node", action="store_true", help="with --stdio, run under Node instead of wasmtime")
args = ap.parse_args()
tmp = tempfile.mkdtemp()

def compile_(src, out):
    if True:
        cmd = ["node", os.path.join(here, "..", "host", "run_stdio.mjs"), args.stdio] if args.node else ["wasmtime", "run", args.stdio]
        with open(src, "rb") as fin:
            p = subprocess.run(cmd, stdin=fin, capture_output=True)
        if p.returncode == 0:
            open(out, "wb").write(p.stdout)
        return p.returncode, p.stdout.decode("latin1") + p.stderr.decode("latin1")

bad = 0
rej = sorted(glob.glob(os.path.join(here, "typecheck/reject/*.dw")))
skipped = 0
for f in rej:
    want = open(f).readline().split("expect:", 1)[1].strip()
    rc, msg = compile_(f, os.path.join(tmp, "x.wasm"))
    ok = rc != 0 and want in msg
    if not ok:
        bad += 1
        print(f"FAIL reject {os.path.basename(f)}: rc={rc} msg={msg.strip()!r} want {want!r}")
acc = sorted(glob.glob(os.path.join(here, "typecheck/accept/*.dw")))
for f in acc:
    out = os.path.join(tmp, "a.wasm")
    rc, msg = compile_(f, out)
    if rc != 0:
        bad += 1
        print(f"FAIL accept {os.path.basename(f)}: {msg.strip()}")
        continue
    v = subprocess.run(["wasm-tools", "validate", out], capture_output=True, text=True)
    r = subprocess.run(["wasmtime", "run", out], capture_output=True, text=True)
    want = open(f[:-3] + ".out").read()
    if v.returncode != 0 or r.stdout != want:
        bad += 1
        print(f"FAIL accept {os.path.basename(f)}: validate={v.returncode} out={r.stdout!r} want {want!r}")
print(f"typecheck suite: {len(rej)} rejected as expected, {len(acc)} accepted and run, {bad} failures")
sys.exit(1 if bad else 0)
