#!/usr/bin/env python3
"""The generated sources still match their generators (0.68).

Two files in compiler/src are written by a script, not by hand: 06_tables.dw by tools/gen_tables.py and
10_helpers.dw by tools/gen_helpers.py. Nothing checked that they still agreed with the scripts, so a
stale generated file would be a silent difference between what the repository says and what the
generator produces.

The gate regenerates both into place, compares them byte for byte with what was committed, restores the
committed version, and fails on any difference. For 10_helpers.dw this is also a fixpoint check: the
helper bodies are lifted out of a module built by the compiler, so a compiler that emits its helpers
differently must produce a different 10_helpers.dw, and this gate says so instead of letting the two
drift apart.

usage: generated.py
"""
import difflib, os, shutil, subprocess, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
PAIRS = [("tools/gen_tables.py", "compiler/src/06_tables.dw"),
         ("tools/gen_helpers.py", "compiler/src/10_helpers.dw")]
bad = 0
for gen, out in PAIRS:
    keep = "/tmp/gened_%s" % os.path.basename(out)
    shutil.copyfile(out, keep)
    r = subprocess.run([sys.executable, gen], capture_output=True)
    if r.returncode:
        print("FAIL %-28s generator exited %d: %s" % (out, r.returncode, (r.stdout + r.stderr).decode()[:200]))
        shutil.copyfile(keep, out)
        bad += 1
        continue
    new = open(out, "rb").read()
    old = open(keep, "rb").read()
    shutil.copyfile(keep, out)
    if new == old:
        print("ok   %-28s regenerated identically (%d bytes)" % (out, len(old)))
        continue
    bad += 1
    d = list(difflib.unified_diff(old.decode("utf-8", "replace").split("\n"),
                                  new.decode("utf-8", "replace").split("\n"), "committed", "regenerated", n=1))
    print("FAIL %-28s regenerated differs, %d line(s):" % (out, len(d)))
    for line in d[:12]:
        print("     " + line[:160])
print("generated: %d file(s) checked, %d failures" % (len(PAIRS), bad))
sys.exit(1 if bad else 0)
