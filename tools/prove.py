#!/usr/bin/env python3
"""One command bootstrap proof (make prove).

The committed seed checksum is verified, then the seed compiles the current
compiler/dwc.dw in three stages on wasmtime and Node. Stage 2 must equal stage 3
on each host, both hosts must agree, and the result must equal dist/dwc.wasm.

The historical Rust source and its tags are not part of this checkout; this
proof starts at the committed seed. Python only runs the script."""
import hashlib, os, shutil, subprocess, sys, tempfile, json

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SEED = os.path.join(ROOT, "seed", "dwc-0.5.0.wasm")
SRC = os.path.join(ROOT, "compiler", "dwc.dw")
sha = lambda b: hashlib.sha256(b).hexdigest()
fails = []
def check(name, ok):
    print("%-60s %s" % (name, "ok" if ok else "FAILED"))
    if not ok: fails.append(name)

def run(host, wasm, data):
    cmd = ["wasmtime", "run", wasm] if host == "wasmtime" else ["node", os.path.join(ROOT, "host", "run_stdio.mjs"), wasm]
    p = subprocess.run(cmd, input=data, capture_output=True)
    if p.returncode: sys.exit("compile failed: " + p.stdout.decode("latin1")[:200])
    return p.stdout

def stage1_source(src):
    # The seed does not know the exit1 built-in; stage 1 swaps the marked line
    # for trap(), exactly as tools/bootstrap.py does.
    out = []
    swapped = 0
    for line in src.decode().splitlines(True):
        if "@stage1=" in line:
            indent = line[:len(line) - len(line.lstrip())]
            repl = line.split("@stage1=", 1)[1].split("//")[0].strip()
            out.append(indent + repl + "\n")
            swapped += 1
        else:
            out.append(line)
    if swapped != 1:
        sys.exit("the stage-1 marker appears %d times, wanted exactly 1" % swapped)
    return "".join(out).encode()

seed = open(SEED, "rb").read()
print("seed        %6d bytes  sha256 %s" % (len(seed), sha(seed)))
check("seed sha256", sha(seed) == "bcf21b0151a050a3ef02e1c09b5a1db1ab84f21d4dca720f35774a64e87f6337")
work = tempfile.mkdtemp(prefix="dwasm-prove-")

cur_src = open(SRC, "rb").read()
stage1_src = stage1_source(cur_src)
finals = []
for host in ("wasmtime", "node"):
    cur = SEED; outs = []
    for st in (1, 2, 3):
        b = run(host, cur, stage1_src if st == 1 else cur_src)
        cur = os.path.join(work, "s%d-%s.wasm" % (st, host)); open(cur, "wb").write(b); outs.append(b)
        print("S[%s] stage %d %6d bytes sha256 %s" % (host, st, len(b), sha(b)))
    check("S[%s]: stage2 == stage3" % host, outs[1] == outs[2])
    finals.append(outs[2])
check("S: wasmtime and Node agree", finals[0] == finals[1])
dist = open(os.path.join(ROOT, "dist", "dwc.wasm"), "rb").read()
check("S: result == dist/dwc.wasm", finals[0] == dist)
print("dist/dwc.wasm sha256 %s" % sha(dist))
shutil.rmtree(work)
sys.exit(1 if fails else 0)
