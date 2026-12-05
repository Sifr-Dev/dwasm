#!/usr/bin/env python3
"""Gap table: dwasm against clang and wasm-opt, size and run time, plus determinism. usage: run.py ROUNDS
Tools (paths in env): CLANG (wasi-sdk 24, clang 18.1.2), WASMOPT (binaryen 119). Raw data to raw.json, table to GAP.md."""
import hashlib, json, os, random, statistics, subprocess, sys, time
ROUNDS = int(sys.argv[1]); HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(os.path.dirname(HERE))
CLANG = os.environ.get("CLANG", "/tmp/wasi-sdk-24.0-x86_64-linux/bin/clang"); WASMOPT = os.environ.get("WASMOPT", "/tmp/binaryen-version_119/bin/wasm-opt")
DWC = os.path.join(ROOT, "dist/dwc.wasm"); OUT = "/tmp/gap"; os.makedirs(OUT, exist_ok=True)
K = ["fib", "collatz", "primes", "gcd", "sieve", "matmul", "float", "sum"]
if len(sys.argv) > 2: K = sys.argv[2].split(",")  # a subset, for one kernel at a time
def sh(cmd, **kw): return subprocess.run(cmd, capture_output=True, **kw)
def build(k, cwd=None, env=None, srcdir=None):
    src = lambda ext: os.path.join(srcdir or HERE, k + ext)
    o = {}
    o["dwasm"] = sh(["wasmtime", "run", DWC], stdin=open(src(".dw"), "rb"), cwd=cwd, env=env).stdout
    cl = lambda lvl: sh([CLANG, "--target=wasm32-wasi", lvl, "-nostdlib", "-Wl,--no-entry", "-Wl,--export=_start", "-Wl,-z,stack-size=65536", "-o", "/dev/stdout", src(".c")], cwd=cwd, env=env).stdout
    o["clang -O0"] = cl("-O0"); o["clang -O2"] = cl("-O2")
    def wo(b, lvl):
        p = os.path.join(OUT, "tmp_%d.wasm" % os.getpid()); open(p, "wb").write(b)
        return sh([WASMOPT, "--enable-simd", "--enable-tail-call", lvl, p, "-o", "/dev/stdout"], cwd=cwd, env=env).stdout
    o["dwasm + wasm-opt -O2"] = wo(o["dwasm"], "-O2"); o["dwasm + wasm-opt -O3"] = wo(o["dwasm"], "-O3"); o["clang -O2 + wasm-opt -O3"] = wo(o["clang -O2"], "-O3")
    return o
V = ["dwasm", "dwasm + wasm-opt -O2", "dwasm + wasm-opt -O3", "clang -O0", "clang -O2", "clang -O2 + wasm-opt -O3"]
raw = {"sizes": {}, "outputs": {}, "times_ms": {}, "versions": {}}
raw["versions"] = {"clang": sh([CLANG, "--version"]).stdout.decode().split("\n")[0], "wasm-opt": sh([WASMOPT, "--version"]).stdout.decode().strip(), "wasmtime": sh(["wasmtime", "--version"]).stdout.decode().strip(), "dwasm": sh(["git", "-C", ROOT, "describe", "--tags"]).stdout.decode().strip(), "cpus": os.cpu_count()}
files = {}
for k in K:
    o = build(k)
    for v in V:
        p = os.path.join(OUT, "%s__%s.wasm" % (v.replace(" ", "_").replace("+", "p"), k)); open(p, "wb").write(o[v]); files[(k, v)] = p
        raw["sizes"][k + "|" + v] = len(o[v]); raw["outputs"][k + "|" + v] = sh(["wasmtime", "run", p]).stdout.decode().split()
    outs = {tuple(raw["outputs"][k + "|" + v]) for v in V}
    assert len(outs) == 1, ("outputs differ", k, outs)
order = [(k, v) for k in K for v in V]
pre = {}
for (k, v), p in files.items():
    c = p + ".cwasm"
    sh(["wasmtime", "compile", "-o", c, p])
    pre[(k, v)] = c
for r in range(ROUNDS):
    random.Random(r).shuffle(order)
    for k, v in order:
        a = time.perf_counter(); sh(["wasmtime", "run", "--allow-precompiled", pre[(k, v)]]); raw["times_ms"].setdefault(k + "|" + v, []).append((time.perf_counter() - a) * 1000)
# determinism: same inputs built again (5 times), from another cwd and source path, with an empty environment, pinned to one CPU
det = {}
import shutil
alt = "/tmp/gap_alt_src_dir"; shutil.rmtree(alt, ignore_errors=True); os.makedirs(alt)
for ext in (".dw", ".c"):
    for k in K: shutil.copy(os.path.join(HERE, k + ext), alt)
def digest(o): return {v: hashlib.sha256(o[v]).hexdigest() for v in V}
base = {k: digest(build(k)) for k in K}
conds = {"repeat x5": [dict() for _ in range(5)], "other cwd and source path": [dict(cwd="/tmp", srcdir=alt)],
         "empty environment": [dict(env={"PATH": os.environ["PATH"], "HOME": os.environ["HOME"]})], "TZ and LANG changed": [dict(env=dict(os.environ, TZ="Pacific/Auckland", LANG="tr_TR.UTF-8"))]}
for name, runs in conds.items():
    same = {v: 0 for v in V}; tot = 0
    for kw in runs:
        for k in K:
            d = digest(build(k, **kw)); tot += 1
            for v in V: same[v] += d[v] == base[k][v]
    det[name] = {"builds_per_variant": tot, "identical": same}
raw["determinism"] = det; json.dump(raw, open(os.path.join(HERE, "raw.json"), "w"), indent=1)
med = lambda k, v: statistics.median(raw["times_ms"][k + "|" + v])
L = ["# dwasm against clang and wasm-opt\n", "Versions: %s; %s; %s; dwasm %s. Machine: %d CPUs, shared. %d interleaved rounds, median of `wasmtime run --allow-precompiled` wall time on modules compiled once up front, so the measurement is execution and process start, not compilation (ms). Sizes are whole modules in bytes, unstripped; the C builds are freestanding (`-nostdlib`, own `print` over WASI `fd_write`), the D builds include dwasm's own print helpers. All six builds print identical output for every program (checked).\n" % (raw["versions"]["clang"], raw["versions"]["wasm-opt"], raw["versions"]["wasmtime"], raw["versions"]["dwasm"], raw["versions"]["cpus"], ROUNDS)]
L.append("## Size (bytes)\n\n| program | " + " | ".join(V) + " |\n|---|" + "---|" * len(V))
for k in K: L.append("| %s | " % k + " | ".join(str(raw["sizes"][k + "|" + v]) for v in V) + " |")
L.append("\n## Run time (ms, median)\n\n| program | " + " | ".join(V) + " |\n|---|" + "---|" * len(V))
for k in K: L.append("| %s | " % k + " | ".join("%.1f" % med(k, v) for v in V) + " |")
L.append("\n## Run time relative to dwasm (below 1 means faster than dwasm)\n\n| program | " + " | ".join(V[1:]) + " |\n|---|" + "---|" * (len(V) - 1))
for k in K: L.append("| %s | " % k + " | ".join("%.2f" % (med(k, v) / med(k, "dwasm")) for v in V[1:]) + " |")
L.append("\n## Determinism (identical sha256 to the first build, builds per variant)\n\n| condition | builds | " + " | ".join(V) + " |\n|---|---|" + "---|" * len(V))
for n, d in det.items(): L.append("| %s | %d | " % (n, d["builds_per_variant"]) + " | ".join("%d" % d["identical"][v] for v in V) + " |")
open(os.path.join(HERE, "GAP.md"), "w").write("\n".join(L) + "\n"); print("\n".join(L))
