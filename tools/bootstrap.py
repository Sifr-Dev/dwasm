#!/usr/bin/env python3
"""Builds the compiler from the seed and checks the fixpoint.

stage 1: the seed compiles compiler/dwc.dw
stage 2: stage 1 compiles it again
stage 3: stage 2 compiles it again
Stage 2 and stage 3 must be the same bytes. Stage 3 is written to dist/dwc.wasm.
Stage 1 may differ from stage 2 when the compiler's own output changed since the
seed was built; that is reported, not an error. Runs under wasmtime and Node."""
import hashlib, os, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SEED = os.path.join(ROOT, "seed", "dwc-0.5.0.wasm")
SRC = os.path.join(ROOT, "compiler", "dwc.dw")
OUT = os.path.join(ROOT, "dist", "dwc.wasm")

def stage1_source(src):
    """The seed does not know the exit1 built-in, so stage 1 is compiled from the same source with the one
    marked line swapped for trap(). Stage 2 and stage 3 compile the real source, which calls exit1. The line
    carries its own replacement, so the swap is exact and there is only ever one source file."""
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


def run(host, wasm, src=None):
    cmd = ["wasmtime", "run", wasm] if host == "wasmtime" else ["node", os.path.join(ROOT, "host", "run_stdio.mjs"), wasm]
    data = src if src is not None else open(SRC, "rb").read()
    p = subprocess.run(cmd, input=data, capture_output=True)
    if p.returncode != 0:
        sys.exit("compile failed: " + p.stdout.decode("latin1")[:300] + p.stderr.decode("latin1")[:300])
    return p.stdout

sha = lambda b: hashlib.sha256(b).hexdigest()
bad = 0
final = None
for host in ("wasmtime", "node"):
    cur = SEED
    sizes = []
    outs = []
    for stage in (1, 2, 3):
        b = run(host, cur, stage1_source(open(SRC, "rb").read()) if stage == 1 else None)
        cur = os.path.join("/tmp", "dwasm-stage%d-%s.wasm" % (stage, host))
        open(cur, "wb").write(b)
        outs.append(b)
        print("[%s] stage %d: %d bytes sha256 %s" % (host, stage, len(b), sha(b)[:16]))
    ok = outs[1] == outs[2]
    print("[%s] stage2 == stage3: %s    stage1 == stage2: %s" % (host, ok, outs[0] == outs[1]))
    if not ok:
        bad += 1
    final = outs[2] if final is None else final
    if outs[2] != final:
        print("hosts disagree"); bad += 1
os.makedirs(os.path.dirname(OUT), exist_ok=True)
open(OUT, "wb").write(final)
print("wrote %s (%d bytes, sha256 %s)" % (OUT, len(final), sha(final)))
sys.exit(1 if bad else 0)
