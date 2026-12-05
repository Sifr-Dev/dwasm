#!/usr/bin/env python3
"""Check every figure against raw data.
usage: check_numbers.py raw.json [doc.md ...]
1. recompute medians from raw samples and compare with the summary stored in the JSON;
2. every table row in the given docs whose first cell names a contender of this run must match the
   recomputed total/startup/marginal (2 decimals). Rows from other runs are ignored (no match on name set)."""
import json, re, statistics, sys
d = json.load(open(sys.argv[1])); bad = 0
L, O = d["raw_ms"]["large"], d["raw_ms"]["one"]
calc = {}
for n, r in d["results"].items():
    if n not in L: continue
    b, o = statistics.median(L[n]), statistics.median(O[n])
    calc[n] = (round(b, 2), round(o, 2), round(b - o, 2))
    if (r["total_ms"], r["startup_ms"], r["marginal_ms"]) != calc[n]:
        print("MISMATCH summary vs raw:", n, calc[n]); bad += 1
    if len(L[n]) != r["samples"]: print("sample count", n); bad += 1
for doc in sys.argv[2:]:
    found = 0
    for line in open(doc):
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if cells and cells[0] in calc and len(cells) >= 5:
            found += 1
            try: got = tuple(float(c) for c in cells[2:5])
            except ValueError: continue
            if got != calc[cells[0]]:
                print("MISMATCH %s: %s has %s, raw gives %s" % (doc, cells[0], got, calc[cells[0]])); bad += 1
    print("%s: %d rows checked" % (doc, found))
print("check_numbers:", "FAIL" if bad else "ok", "(%d contenders)" % len(calc))
sys.exit(1 if bad else 0)
