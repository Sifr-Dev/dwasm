#!/usr/bin/env python3
"""Every gate, in one run, with one line each and a summary at the end.

The Makefile used to run the gates as separate recipe lines, so the first failing gate stopped make
and every gate after it never ran. That is how the validator sat rejecting 13 modules from 0.55 to
0.60 without anyone seeing it: tools/ddc.py failed in front of it. Here each gate runs whatever the
ones before it did, and the exit code at the end is 1 when any gate failed.

usage: gates.py [--only name[,name...]] [--skip name[,name...]] [--quiet]
"""
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)

PY = sys.executable
# name, argv, seconds before the gate is called stuck
GATES = [
    ("check", [PY, "verify/check.py"], 300),
    ("select", [PY, "verify/select_gate.py"], 300),
    ("typecheck", [PY, "verify/typecheck.py"], 300),
    ("typecheck-node", [PY, "verify/typecheck.py", "--node"], 300),
    ("diag", [PY, "verify/diag.py"], 300),
    ("depth", [PY, "verify/depth.py"], 300),
    ("sandbox", ["node", "verify/sandbox.mjs"], 300),
    ("exports", ["node", "verify/exports.mjs"], 300),
    ("hostile", ["node", "verify/hostile.mjs"], 300),
    ("ddc", [PY, "tools/ddc.py"], 300),
    ("gapbytes", [PY, "verify/gapbytes.py"], 600),
    ("rgwalk", [PY, "verify/rgwalk.py"], 300),
    ("conformance-d", [PY, "conformance/run.py", "wasmtime run dist/dwc.wasm"], 600),
    ("conformance-py", [PY, "conformance/run.py", "python3 tools/pydwc.py"], 600),
    ("recipe", ["sh", "verify/recipe.sh"], 300),
    ("validator", [PY, "validator/check.py"], 600),
    ("floatlit", [PY, "verify/floatlit.py", "1", "3000"], 600),
    ("fuzz-1", [PY, "verify/fuzz.py", "1", "400"], 600),
    ("fuzz-2", [PY, "verify/fuzz.py", "2", "400"], 600),
    ("imports-many", [PY, "verify/imports_many.py"], 300),
    ("structs-stress", [PY, "verify/structs_stress.py"], 300),
    ("fold", [PY, "verify/fold.py", "1", "300"], 300),
    ("strength", [PY, "verify/strength.py", "1", "120"], 300),
    ("bounds", [PY, "verify/bounds.py", "1", "200"], 300),
    ("fill", [PY, "verify/fill.py"], 300),
    ("f64array", [PY, "verify/f64array.py"], 300),
    ("bytearray", [PY, "verify/bytearray.py"], 300),
    ("bytesimd", [PY, "verify/bytesimd.py"], 300),
    ("f64simd", [PY, "verify/f64simd.py"], 300),
    ("adversarial", [PY, "verify/adversarial.py"], 300),
    ("generated", [PY, "verify/generated.py"], 300),
    ("helper", [PY, "verify/helper.py", "1", "150"], 300),
    ("boolean", [PY, "verify/boolean.py", "1", "150"], 300),
    ("divconst", [PY, "verify/divconst.py"], 300),
    ("divshare", [PY, "verify/divshare.py"], 300),
    ("ivstep", [PY, "verify/ivstep.py"], 300),
    ("ceval", [PY, "verify/ceval.py"], 600),
    ("limits", [PY, "verify/limits.py"], 1800),
    ("dead", [PY, "verify/dead.py"], 300),
    ("hoist", [PY, "verify/hoist.py"], 300),
    ("inline", [PY, "verify/inline.py"], 300),
    ("cse", [PY, "verify/cse.py"], 300),
    ("cse2", [PY, "verify/cse2.py"], 300),
    ("deadfn", [PY, "verify/deadfn.py"], 300),
    ("checkfree", [PY, "verify/checkfree.py"], 300),
]


def last_line(out, n=1):
    lines = [l.strip() for l in out.strip().split("\n") if l.strip()]
    return " | ".join(lines[-n:]) if lines else ""


def main(argv):
    only, skip, quiet = None, set(), False
    i = 1
    while i < len(argv):
        a = argv[i]
        if a == "--only":
            i += 1
            only = set(argv[i].split(","))
        elif a == "--skip":
            i += 1
            skip |= set(argv[i].split(","))
        elif a == "--quiet":
            quiet = True
        else:
            raise SystemExit("gates: unknown argument %s" % a)
        i += 1
    picked = [g for g in GATES if (only is None or g[0] in only) and g[0] not in skip]
    failed = []
    for name, cmd, limit in picked:
        t0 = time.time()
        try:
            p = subprocess.run(cmd, capture_output=True, timeout=limit)
            out = (p.stdout + p.stderr).decode("utf-8", "replace")
            ok = p.returncode == 0
            why = "" if ok else "exit %d: %s" % (p.returncode, last_line(out, 3))
        except subprocess.TimeoutExpired:
            ok, why = False, "stuck after %d s" % limit
        ms = int((time.time() - t0) * 1000)
        if ok:
            print("%-16s pass %6d ms  %s" % (name, ms, last_line(out)))
        else:
            failed.append(name)
            print("%-16s FAIL %6d ms  %s" % (name, ms, why))
        sys.stdout.flush()
    print("gates: %d ran, %d passed, %d failed%s"
          % (len(picked), len(picked) - len(failed), len(failed),
             (": " + ", ".join(failed)) if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
