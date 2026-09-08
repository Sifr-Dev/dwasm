#!/usr/bin/env python3
"""Every gap kernel, through both compilers: the same output always, the same bytes unless it is a known
divergence.

The two compilers are supposed to produce one module for one program. Three kernels break that, all in the
same direction: the D compiler hoists a loop-invariant constant element or field address out of a loop into
a local of its own and the Python reference recomputes the address from the index every iteration. The output
is the same and both modules are semantically correct; this is a missing optimisation in the reference, not a
wrong module. The gate pins the difference instead of hiding it:

  hotarray.dw     acc[0] in `while i < N { acc[0] = acc[0] + i }`: D hoists &acc[0] = base + (i*0+0)*4,
                  which its interval proof reduces to base, into a pointer local and adds through it; the
                  reference writes base + 0 every iteration.
  pairret_arr.dw  out[0] and out[1] in the accumulation loop: D hoists both constant element addresses
                  (base + 0 and base + 4) into two pointer locals; the reference recomputes each base + k*4.
  structs.dw      p.x and p.y in `while i < N { p.x = p.x + 3; p.y = p.y + i64(p.x) }`: D hoists the two
                  static field addresses (base + 0 and base + 8) into locals; the reference recomputes them.

Every kernel in bench/gap must compile in both compilers, both modules must run and print the same thing, and
the bytes must be identical, except for the kernels in DIVERGE, whose sizes are recorded here. A new kernel
that starts diverging fails, and so does a recorded one whose size changes, which is how a divergence gets
noticed instead of being remembered. Making these byte-identical would mean teaching the Python reference
the loop-invariant address hoist; until then the D side is the intended code and the reference is the
conservative one. usage: gapbytes.py
"""
import glob
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
WASM = os.environ.get("DASM_WASM", "dist/dwc.wasm")
PYC = [sys.executable, os.environ.get("DASM_PY", "tools/pydwc.py")]

# kernel: (D bytes, reference bytes) at the time this gate was written. Both sizes are asserted, so a change
# on either side shows up here rather than in a stale note. The direction is always the same: D hoists a
# loop-invariant constant element/field address into a pointer local, the reference recomputes it; outputs
# are identical and both are correct. See the module docstring for the exact address in each kernel.
DIVERGE = {
    "hotarray.dw": (451, 432),
    "pairret_arr.dw": (584, 545),
    "structs.dw": (523, 485),
}

bad = 0
n = 0
same = 0


def fail(name, why):
    global bad
    bad += 1
    print("FAIL %-18s %s" % (name, why))


for path in sorted(glob.glob("bench/gap/*.dw")):
    name = os.path.basename(path)
    n += 1
    src = open(path, "rb").read()
    rd = subprocess.run(["wasmtime", "run", WASM], input=src, capture_output=True, timeout=120)
    rp = subprocess.run(PYC, input=src, capture_output=True, timeout=300)
    if rd.returncode != 0 or rp.returncode != 0:
        fail(name, "rejected: D %d %r, reference %d %r" % (rd.returncode, rd.stderr[-120:], rp.returncode,
                                                          rp.stderr[-120:]))
        continue
    dm, pm = "/tmp/gapbytes-d.wasm", "/tmp/gapbytes-p.wasm"
    open(dm, "wb").write(rd.stdout)
    open(pm, "wb").write(rp.stdout)
    ok = subprocess.run(["wasm-tools", "validate", dm], capture_output=True).returncode == 0
    if not ok:
        fail(name, "the module from this compiler does not validate")
        continue
    od = subprocess.run(["wasmtime", "run", dm], capture_output=True, timeout=300)
    op = subprocess.run(["wasmtime", "run", pm], capture_output=True, timeout=300)
    if od.returncode != 0 or op.returncode != 0:
        fail(name, "trap at run time: D %d, reference %d" % (od.returncode, op.returncode))
        continue
    if od.stdout != op.stdout:
        fail(name, "output differs: D %r, reference %r" % (od.stdout[:60], op.stdout[:60]))
        continue
    if name in DIVERGE:
        want = DIVERGE[name]
        got = (len(rd.stdout), len(rp.stdout))
        if got != want:
            fail(name, "known divergence changed size: %s, recorded %s" % (got, want))
        else:
            print("ok   %-18s %5d and %5d bytes, known divergence, same output %r"
                  % (name, got[0], got[1], od.stdout[:24]))
        continue
    if rd.stdout != rp.stdout:
        fail(name, "bytes differ: %d from this compiler, %d from the reference, and the kernel is not in "
                   "DIVERGE" % (len(rd.stdout), len(rp.stdout)))
        continue
    same += 1
    print("ok   %-18s %5d bytes, identical, output %r" % (name, len(rd.stdout), od.stdout[:24]))

print("gap bytes: %d kernels, %d byte identical, %d known divergences, %d failures"
      % (n, same, len(DIVERGE), bad))
sys.exit(1 if bad else 0)
