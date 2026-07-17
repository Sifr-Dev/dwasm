#!/usr/bin/env python3
"""Interleaved A/B timing of compiler builds (stdin to stdout, under wasmtime).
usage: ab.py RUNS label=path [label=path ...]
Each round runs every build once on the 250 KB input, in a rotating order, both
as a plain module and precompiled. Prints the median total and the median on a
one line program, and the difference between them (the marginal cost)."""
import os, shutil, statistics, subprocess, sys, tempfile, time
HERE = os.path.dirname(os.path.abspath(__file__))
RUNS = int(sys.argv[1])
specs = [a.split("=", 1) for a in sys.argv[2:]]
tmp = tempfile.mkdtemp()
shutil.copy(os.path.join(HERE, "large.dw"), os.path.join(tmp, "large.dw"))
open(os.path.join(tmp, "one.dw"), "w").write("fn main() -> i32 { print(1); return 0; }\n")
cmds = {}
for label, path in specs:
    cw = os.path.join(tmp, label + ".cwasm")
    subprocess.run(["wasmtime", "compile", path, "-o", cw], check=True)
    cmds[label + " wasm"] = ["wasmtime", "run", path]
    cmds[label + " aot"] = ["wasmtime", "run", "--allow-precompiled", cw]
def run(cmd, src):
    t = time.perf_counter()
    with open(os.path.join(tmp, src), "rb") as f:
        p = subprocess.run(cmd, stdin=f, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if p.returncode != 0: sys.exit("failed " + " ".join(cmd))
    return (time.perf_counter() - t) * 1000
names = list(cmds)
res = {s: {n: [] for n in names} for s in ("large.dw", "one.dw")}
for r in range(RUNS):
    order = names[r % len(names):] + names[:r % len(names)]
    for n in order:
        for s in res:
            res[s][n].append(run(cmds[n], s))
for n in names:
    b = statistics.median(res["large.dw"][n]); o = statistics.median(res["one.dw"][n])
    q = lambda xs: statistics.quantiles(xs, n=4)[0]
    print("%-28s total %6.2f  startup %5.2f  marginal %5.2f   (p25 total %6.2f, p25 startup %5.2f)" % (
        n, b, o, b - o, q(res["large.dw"][n]), q(res["one.dw"][n])))
