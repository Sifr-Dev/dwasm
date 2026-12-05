#!/usr/bin/env python3
"""Every program in typecheck/reject must fail with its message at line:col, then
the source line itself, then a caret under that column. The line and column are
checked against the position the message names, and the caret against the line."""
import glob, os, re, subprocess, sys
here = os.path.dirname(os.path.abspath(__file__))
wasm = os.path.join(here, "..", "dist", "dwc.wasm")
bad = n = 0
for f in sorted(glob.glob(os.path.join(here, "typecheck/reject/*.dw"))):
    src = open(f, encoding="utf-8").read()
    p = subprocess.run(["wasmtime", "run", wasm], input=src.encode(), capture_output=True)
    out = p.stdout.decode("utf-8", "replace").split("\n")
    m = re.match(r"(\d+):(\d+): ", out[0])
    n += 1
    if not m:
        bad += 1; print("FAIL no position:", os.path.basename(f), out[0]); continue
    line, col = int(m.group(1)), int(m.group(2))
    lines = src.split("\n")
    if line > len(lines) or col - 1 > len(lines[line - 1]):
        bad += 1; print("FAIL position outside the source:", os.path.basename(f), line, col); continue
    want_line = lines[line - 1]
    caret = out[2] if len(out) > 2 else ""
    want_caret = "".join("\t" if c == "\t" else " " for c in want_line[:col - 1]) + "^"
    if out[1] != want_line or caret != want_caret:
        bad += 1; print("FAIL excerpt:", os.path.basename(f), repr(out[1:3]))
print("diagnostics: %d rejected programs, %d with a wrong excerpt or caret" % (n, bad))
sys.exit(1 if bad else 0)
