#!/usr/bin/env python3
"""Conformance suite for the D language. Any compiler can be tested.

usage: run.py "COMMAND"        COMMAND reads D source on stdin and writes a WebAssembly module
                               to stdout, or exits non-zero to reject the program.
e.g.   run.py "wasmtime run dist/dwc.wasm"
       run.py "python3 tools/pydwc.py"

accept/NAME.dw  must compile (programs with `import fn` run with host/env.wasm preloaded as module "env"); the module must pass `wasm-tools validate`; run with
                `wasmtime run` and stdin from NAME.in (empty if absent) it must print exactly NAME.out; it must exit
                non-zero (a trap) if and only if NAME.trap exists.
reject/NAME.dw  must be rejected: non-zero exit and no module on stdout.
The expected outputs were written by hand from docs/SPEC.md, not copied from a compiler."""
import glob, os, shlex, subprocess, sys, tempfile
here = os.path.dirname(os.path.abspath(__file__))
if len(sys.argv) != 2: sys.exit(__doc__)
cmd = shlex.split(sys.argv[1])
tmp = tempfile.mkdtemp()
bad = 0; na = nr = 0
ff = os.environ.get("FAIL_FAST") == "1"
for f in sorted(glob.glob(here + "/accept/*.dw")):
    if ff and bad: break
    name = os.path.basename(f)[:-3]; na += 1
    try:
        p = subprocess.run(cmd, stdin=open(f, "rb"), capture_output=True, timeout=60)
    except subprocess.TimeoutExpired:
        bad += 1; print("FAIL accept %s: compiler timed out" % name); continue
    if p.returncode:
        bad += 1; print("FAIL accept %s: rejected: %s" % (name, p.stdout[:120])); continue
    m = os.path.join(tmp, "m.wasm"); open(m, "wb").write(p.stdout)
    v = subprocess.run(["wasm-tools", "validate", m], capture_output=True, text=True)
    if v.returncode:
        bad += 1; print("FAIL accept %s: module does not validate: %s" % (name, v.stderr.strip()[:120])); continue
    try:
        r = subprocess.run(["wasmtime", "run", "--preload", "env=" + here + "/../host/env.wasm", m], capture_output=True, input=(open(f[:-3] + ".in", "rb").read() if os.path.exists(f[:-3] + ".in") else b""), timeout=float(os.environ.get("RUN_TIMEOUT", "10")))
    except subprocess.TimeoutExpired:
        bad += 1; print("FAIL accept %s: the program did not finish in time" % name); continue
    want = open(f[:-3] + ".out", "rb").read()
    trap = os.path.exists(f[:-3] + ".trap")
    if r.stdout != want or (r.returncode != 0) != trap:
        bad += 1; print("FAIL accept %s: out %r (want %r) rc %d trap-expected %s" % (name, r.stdout[:60], want[:60], r.returncode, trap))
for f in sorted(glob.glob(here + "/reject/*.dw")):
    if ff and bad: break
    name = os.path.basename(f)[:-3]; nr += 1
    p = subprocess.run(cmd, stdin=open(f, "rb"), capture_output=True)
    if p.returncode == 0 or p.stdout[:4] == b"\0asm":
        bad += 1; print("FAIL reject %s: was accepted" % name)
if False: pass
print("conformance: %d accept, %d reject, %d failures   [%s]" % (na, nr, bad, sys.argv[1]))
sys.exit(1 if bad else 0)
