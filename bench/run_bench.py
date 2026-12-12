#!/usr/bin/env python3
"""Benchmark: dwasm against other ways of turning a source file into a wasm module.

usage: run_bench.py [ROUNDS]

Every contender is run once per round, in a rotating order, so drift in machine load
lands on all of them alike. The result is the median over the rounds. Each contender is
also run on a one line program, so the process startup can be subtracted to give a
marginal cost. Every output module is checked with wasm-tools validate.

Track A (like for like): the same D source, 301 functions, 250 KB, compiled by
  - dwasm current (compiler in D, run as wasm by wasmtime), as a plain module and precompiled,
  - dwasm 0.9 under Node,
  - dwasm 0.8.0 (the first build with the work stacks) and 0.6.0 (the build before them, with
    nesting limited by the host stack), both from their git tags, run as wasm by wasmtime,
  - dwasm 0.4.0 (the earlier build, written in Rust, run as wasm by wasmtime).
Track B (context): other toolchains. They read other languages, an equivalent
  WebAssembly text file for wat2wasm and wasm-tools, an equivalent AssemblyScript program
  for asc, so these say what each tool costs for a job of this size, not who parses D faster.
The Python reference compiler is timed in process for scale."""
import json, os, platform, shutil, statistics, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
ROUNDS = int(sys.argv[1]) if len(sys.argv) > 1 else 41
sys.path.insert(0, os.path.join(ROOT, "reference"))
from dwasm.check import check  # noqa: E402
from dwasm.codegen import compile_program  # noqa: E402
from dwasm.parser import parse  # noqa: E402

def which(name):
    return shutil.which(name) or (os.path.expanduser("~/bin/" + name) if os.path.exists(os.path.expanduser("~/bin/" + name)) else None)

subprocess.run([sys.executable, os.path.join(HERE, "gen.py")], check=True, capture_output=True)
tmp = tempfile.mkdtemp()
def put(name, data=None, src=None):
    p = os.path.join(tmp, name)
    if src:
        shutil.copy(src, p)
    else:
        open(p, "w").write(data)
    return p

large_dw = put("large.dw", src=os.path.join(HERE, "large.dw"))
one_dw = put("one.dw", "fn main() -> i32 { print(1); return 0; }\n")
large_wat = put("large.wat", src=os.path.join(HERE, "large.wat"))
one_wat = put("one.wat", "(module)\n")
large_ts = put("large.ts", src=os.path.join(HERE, "as", "large.ts"))
one_ts = put("one.ts", "export function f(): i32 { return 1; }\n")

wasmtime, node = which("wasmtime"), which("node")
wat2wasm, wasm_tools = which("wat2wasm"), which("wasm-tools")
asc = os.path.join(HERE, "as", "node_modules", "assemblyscript", "bin", "asc.js")
dwc = os.path.join(ROOT, "dist", "dwc.wasm")
# The historical 0.4.0 build is used only when its tag is available;
# otherwise the benchmark runs without that optional baseline.
old = os.path.join(tmp, "dwasm-0.4.0.wasm")
blob = subprocess.run(["git", "-C", ROOT, "show", "v0.4.0-rust:dist/dwasm-rs.wasm"], capture_output=True)
if blob.returncode == 0:
    open(old, "wb").write(blob.stdout)

def compile_aot(path, name):
    out = os.path.join(tmp, name + ".cwasm")
    subprocess.run([wasmtime, "compile", path, "-o", out], check=True)
    return out

# contender: name -> (track, kind, function(src_kind) -> (command, stdin_path or None, output_path or None))
out_new = os.path.join(tmp, "o_new.wasm")
def stdio(cmd):
    return lambda which_: (cmd, large_dw if which_ == "large" else one_dw, None)
def rust04(wasm):
    def f(which_):
        return ([wasmtime, "run", "--dir", tmp, wasm, "--", large_dw if which_ == "large" else one_dw, "-o", os.path.join(tmp, "o_old.wasm")], None, os.path.join(tmp, "o_old.wasm"))
    return f
def rust04_aot(path):
    def f(which_):
        return ([wasmtime, "run", "--allow-precompiled", "--dir", tmp, path, "--", large_dw if which_ == "large" else one_dw, "-o", os.path.join(tmp, "o_olda.wasm")], None, os.path.join(tmp, "o_olda.wasm"))
    return f
contenders = {}
contenders["dwasm current, wasmtime"] = ("A", stdio([wasmtime, "run", dwc]))
contenders["dwasm current, wasmtime precompiled"] = ("A", stdio([wasmtime, "run", "--allow-precompiled", compile_aot(dwc, "new")]))
contenders["dwasm current, node"] = ("A", stdio([node, os.path.join(ROOT, "host", "run_stdio.mjs"), dwc]))
prev8 = os.path.join(tmp, "dwc-0.8.0.wasm")
blob8 = subprocess.run(["git", "-C", ROOT, "show", "v0.8.0:dist/dwc.wasm"], capture_output=True)
if blob8.returncode == 0:
    open(prev8, "wb").write(blob8.stdout)
    contenders["dwasm 0.8.0 (first work stack build), wasmtime"] = ("A", stdio([wasmtime, "run", prev8]))
prev = os.path.join(tmp, "dwc-0.6.0.wasm")
blob6 = subprocess.run(["git", "-C", ROOT, "show", "v0.6.0:dist/dwc.wasm"], capture_output=True)
if blob6.returncode == 0:
    open(prev, "wb").write(blob6.stdout)
    contenders["dwasm 0.6.0 (nesting limited by the host stack), wasmtime"] = ("A", stdio([wasmtime, "run", prev]))
if os.path.exists(old):
    contenders["dwasm 0.4.0 (Rust build), wasmtime"] = ("A", rust04(old))
    contenders["dwasm 0.4.0 (Rust build), wasmtime precompiled"] = ("A", rust04_aot(compile_aot(old, "old")))
if wat2wasm:
    contenders["wat2wasm (wabt)"] = ("B", lambda w: ([wat2wasm, large_wat if w == "large" else one_wat, "-o", os.path.join(tmp, "o_wat.wasm")], None, os.path.join(tmp, "o_wat.wasm")))
if wasm_tools:
    contenders["wasm-tools parse"] = ("B", lambda w: ([wasm_tools, "parse", large_wat if w == "large" else one_wat, "-o", os.path.join(tmp, "o_wt.wasm")], None, os.path.join(tmp, "o_wt.wasm")))
if os.path.exists(asc):
    for lvl in (0, 1):
        contenders["AssemblyScript asc -O%d" % lvl] = ("B", (lambda lvl: lambda w: ([node, asc, large_ts if w == "large" else one_ts, "-o", os.path.join(tmp, "o_as%d.wasm" % lvl), "--optimizeLevel", str(lvl), "--shrinkLevel", "0", "--runtime", "stub", "--noAssert"], None, os.path.join(tmp, "o_as%d.wasm" % lvl)))(lvl))

def run(spec, which_):
    cmd, stdin_path, out_path = spec(which_)
    t = time.perf_counter()
    if stdin_path:
        with open(stdin_path, "rb") as f:
            p = subprocess.run(cmd, stdin=f, capture_output=True, cwd=tmp)
    else:
        p = subprocess.run(cmd, capture_output=True, cwd=tmp)
    dt = (time.perf_counter() - t) * 1000
    if p.returncode != 0:
        sys.exit("failed: %s\n%s" % (cmd, (p.stderr or p.stdout)[:300]))
    data = open(out_path, "rb").read() if out_path else p.stdout
    return dt, data

LOAD0 = os.getloadavg()
names = list(contenders)
times = {w: {n: [] for n in names} for w in ("large", "one")}
sizes = {}
for r in range(ROUNDS):
    order = names[r % len(names):] + names[:r % len(names)]
    for n in order:
        # the Node and asc runs are slow, so they get fewer rounds
        slow = n.startswith("AssemblyScript")
        if slow and r % 4 != 0:
            continue
        for w in ("large", "one"):
            dt, data = run(contenders[n][1], w)
            times[w][n].append(dt)
            if w == "large":
                sizes[n] = data

for n, data in sizes.items():
    p = os.path.join(tmp, "check.wasm")
    open(p, "wb").write(data)
    v = subprocess.run([wasm_tools, "validate", p], capture_output=True, text=True)
    if v.returncode != 0:
        sys.exit("output of %s does not validate: %s" % (n, v.stderr[:200]))

src_text = open(large_dw).read()
py = []
for _ in range(7):
    t = time.perf_counter()
    pm = compile_program(check(parse(src_text)))
    py.append((time.perf_counter() - t) * 1000)
dwasm_out = sizes["dwasm current, wasmtime"]
identical = dwasm_out == pm
ver = lambda cmd: subprocess.run(cmd, capture_output=True, text=True).stdout.strip()
env = {"platform": platform.platform(), "cpu": platform.processor() or platform.machine(),
       "wasmtime": ver([wasmtime, "--version"]), "node": ver([node, "--version"]),
       "wat2wasm": ver([wat2wasm, "--version"]) if wat2wasm else None,
       "wasm-tools": ver([wasm_tools, "--version"]) if wasm_tools else None,
       "assemblyscript": json.load(open(os.path.join(HERE, "as", "node_modules", "assemblyscript", "package.json")))["version"] if os.path.exists(asc) else None,
       "python": platform.python_version(), "cpu_model": next((l.split(":",1)[1].strip() for l in open("/proc/cpuinfo") if l.startswith("model name")), None), "cpu_count": os.cpu_count(), "loadavg_start": LOAD0, "git_commit": ver(["git","-C",ROOT,"rev-parse","--short","HEAD"]), "dwc_sha256": __import__("hashlib").sha256(open(dwc,"rb").read()).hexdigest()}
res = {"rounds": ROUNDS, "input": {"d_bytes": os.path.getsize(large_dw), "wat_bytes": os.path.getsize(large_wat), "as_bytes": os.path.getsize(large_ts)},
       "dwasm_output_identical_to_python_reference": identical, "environment": env, "results": {}}
print("%-48s %5s %9s %9s %9s %9s" % ("contender", "track", "total ms", "startup", "marginal", "out bytes"))
for n in names:
    b = statistics.median(times["large"][n]); o = statistics.median(times["one"][n])
    res["results"][n] = {"track": contenders[n][0], "total_ms": round(b, 2), "startup_ms": round(o, 2), "marginal_ms": round(b - o, 2),
                         "min_ms": round(min(times["large"][n]), 2), "samples": len(times["large"][n]), "output_bytes": len(sizes[n])}
    print("%-48s %5s %9.2f %9.2f %9.2f %9d" % (n, contenders[n][0], b, o, b - o, len(sizes[n])))
res["results"]["python reference, in process"] = {"track": "context", "total_ms": round(statistics.median(py), 2), "output_bytes": len(pm)}
print("%-48s %5s %9.2f" % ("python reference, in process", "ctx", statistics.median(py)))
print("dwasm output identical to the Python reference:", identical)
res["raw_ms"] = {"large": times["large"], "one": times["one"]}
res["order"] = "round r starts at contender r mod N and wraps; asc runs on every 4th round"
res["loadavg_end"] = os.getloadavg()
out = sys.argv[2] if len(sys.argv) > 2 else os.path.join(HERE, "results.json")
json.dump(res, open(out, "w"), indent=1)
