#!/usr/bin/env python3
"""Render a markdown table from raw benchmark JSON, recomputing every figure from the raw samples.
usage: report.py raw.json"""
import json, statistics, sys
d = json.load(open(sys.argv[1]))
L, O = d["raw_ms"]["large"], d["raw_ms"]["one"]
print("| contender | track | total ms | startup ms | marginal ms | p25 total | samples | output bytes |")
print("|---|---|---|---|---|---|---|---|")
for n, r in d["results"].items():
    if n not in L:
        continue
    b, o = statistics.median(L[n]), statistics.median(O[n])
    p25 = statistics.quantiles(L[n], n=4)[0]
    print("| %s | %s | %.2f | %.2f | %.2f | %.2f | %d | %d |" % (n, r["track"], b, o, b - o, p25, len(L[n]), r["output_bytes"]))
