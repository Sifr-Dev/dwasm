#!/usr/bin/env python3
"""Differential test of the validator in D against wasm-tools validate on mutated modules.

usage: diff.py SEED COUNT
Seeds: compiler output for every conformance program, dist/dwc.wasm and the validator itself.
Each mutant (byte change, deletion, insertion, swap, truncation, opcode replacement) goes to both.
Soundness check: if wv says ok, wasm-tools must say valid. A violation is a bug in wv.
Not a check: wv rejecting a module wasm-tools accepts is allowed (subset), and is counted."""
import glob, os, random, subprocess, sys, tempfile
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
seed, count = int(sys.argv[1]), int(sys.argv[2])
rnd = random.Random(seed)
tmp = tempfile.mkdtemp()
wv = os.path.join(root, "validator", "wv.wasm")
subprocess.run(["wasmtime", "run", os.path.join(root, "dist/dwc.wasm")], stdin=open(os.path.join(root, "validator/wv.dw"), "rb"), stdout=open(wv, "wb"), check=True)
seeds = [open(os.path.join(root, "dist/dwc.wasm"), "rb").read(), open(wv, "rb").read()]
for f in sorted(glob.glob(os.path.join(root, "conformance/accept/*.dw"))):
    p = subprocess.run(["wasmtime", "run", os.path.join(root, "dist/dwc.wasm")], stdin=open(f, "rb"), capture_output=True)
    if p.returncode == 0:
        # modules with a global section are rare in the corpus, so they are repeated to get them mutated more often
        seeds.extend([p.stdout] * (6 if os.path.basename(f).startswith(('global_', 'array_', 'import_', 'struct_')) else 1))
def code_range(b):
    i = 8
    while i < len(b):
        sid = b[i]; i += 1; n = 0; sh = 0
        while True:
            c = b[i]; i += 1; n |= (c & 127) << sh; sh += 7
            if not c & 128: break
        if sid == 10: return i, i + n
        i += n
    return 8, len(b)
def mutate(b):
    b = bytearray(b); k = rnd.randrange(6)
    i = rnd.randrange(8, len(b)) if len(b) > 8 else 0
    if rnd.random() < 0.6 and k < 4:
        lo, hi = code_range(bytes(b)); i = rnd.randrange(lo, hi)
    if k == 0: b[i] ^= 1 << rnd.randrange(8)
    elif k == 1: b[i] = rnd.randrange(256)
    elif k == 2: del b[i]
    elif k == 3: b.insert(i, rnd.randrange(256))
    elif k == 4:
        j = rnd.randrange(8, len(b)); b[i], b[j] = b[j], b[i]
    else: b = b[:i]
    return bytes(b)
def verdicts(m):
    path = os.path.join(tmp, "m.wasm"); open(path, "wb").write(m)
    a = subprocess.run(["wasmtime", "run", wv], stdin=open(path, "rb"), capture_output=True, timeout=30)
    t = subprocess.run(["wasm-tools", "validate", path], capture_output=True)
    return a.returncode == 0 and a.stdout.startswith(b"ok"), t.returncode == 0
both_ok = both_no = wv_strict = unsound = 0
for n in range(count):
    m = mutate(rnd.choice(seeds))
    a, t = verdicts(m)
    if a and t: both_ok += 1
    elif not a and not t: both_no += 1
    elif t and not a: wv_strict += 1
    else:
        unsound += 1; open("/tmp/unsound-%d-%d.wasm" % (seed, n), "wb").write(m); print("UNSOUND mutant %d saved" % n)
print("mutants %d: both accept %d, both reject %d, wv rejects what wasm-tools accepts %d, wv accepts what wasm-tools rejects %d" % (count, both_ok, both_no, wv_strict, unsound))
sys.exit(1 if unsound else 0)
