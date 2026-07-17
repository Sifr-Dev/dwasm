#!/usr/bin/env python3
"""One command bootstrap proof (make prove).

Route R: the Rust compiler at tag v0.5.0-rust (built from git with cargo) compiles the
         0.5.0 D compiler source. The result must equal seed/dwc-0.5.0.wasm.
Route S: the seed compiles the current compiler/dwc.dw, three stages, on wasmtime and Node.
         stage 2 == stage 3 on each host, and both hosts agree.
Route F: the 0.5.0 compiler source compiled by the seed gives the seed back (fixpoint at 0.5).
The tag's Rust source is the root of trust. Python is only used to run this script."""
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

seed = open(SEED, "rb").read()
print("seed        %6d bytes  sha256 %s" % (len(seed), sha(seed)))
work = tempfile.mkdtemp(prefix="dwasm-prove-")

# Route R
rs = os.path.join(work, "rust")
os.makedirs(rs)
arch = subprocess.run(["git", "-C", ROOT, "archive", "v0.5.0-rust"], capture_output=True, check=True).stdout
subprocess.run(["tar", "-x", "-C", rs], input=arch, check=True)
subprocess.run(["sh", "selfhost/build.sh"], cwd=rs, check=True)
subprocess.run(["cargo", "build", "--release", "--offline", "-q"], cwd=rs, check=True)
old_src = open(os.path.join(rs, "selfhost", "dwc.dw"), "rb").read()
r = subprocess.run([os.path.join(rs, "target", "release", "dwasm-rs"), "-", "-o", "-"], input=old_src, capture_output=True, check=True).stdout
print("rust 0.5.0  %6d bytes  sha256 %s   (rustc %s)" % (len(r), sha(r), subprocess.run(["rustc", "--version"], capture_output=True, text=True).stdout.strip()))
check("R: Rust compiler output == seed", r == seed)

# Route F and S
for host in ("wasmtime", "node"):
    f = run(host, SEED, old_src)
    check("F[%s]: seed compiling the 0.5.0 source gives the seed" % host, f == seed)
cur_src = open(SRC, "rb").read()
finals = []
for host in ("wasmtime", "node"):
    cur = SEED; outs = []
    for st in (1, 2, 3):
        b = run(host, cur, cur_src)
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
