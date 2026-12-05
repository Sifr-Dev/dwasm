#!/usr/bin/env python3
"""Interleaved A/B of two compiler builds on the gap kernels. usage: ab.py OLD.wasm NEW.wasm ROUNDS [kernel...]"""
import os, random, statistics, subprocess, sys, time
here = os.path.dirname(os.path.abspath(__file__)); old, new, rounds = sys.argv[1], sys.argv[2], int(sys.argv[3])
K = sys.argv[4:] or "fib collatz primes gcd sieve matmul float".split()
fs = {}
for k in K:
    src = open(os.path.join(here, k + ".dw"), "rb").read()
    for n, c in (("old", old), ("new", new)):
        b = subprocess.run(["wasmtime", "run", c], input=src, capture_output=True).stdout; p = "/tmp/ab_%s_%s.wasm" % (n, k); open(p, "wb").write(b); fs[(k, n)] = (p, len(b))
    assert subprocess.run(["wasmtime", "run", fs[(k, "old")][0]], capture_output=True).stdout == subprocess.run(["wasmtime", "run", fs[(k, "new")][0]], capture_output=True).stdout, k
T = {x: [] for x in fs}; o = list(fs)
for r in range(rounds):
    random.Random(r).shuffle(o)
    for x in o:
        a = time.perf_counter(); subprocess.run(["wasmtime", "run", fs[x][0]], capture_output=True); T[x].append((time.perf_counter() - a) * 1000)
for k in K:
    a, b = statistics.median(T[(k, "old")]), statistics.median(T[(k, "new")])
    print("%-8s old %7.1f ms %4d B   new %7.1f ms %4d B   ratio %.2f" % (k, a, fs[(k, "old")][1], b, fs[(k, "new")][1], b / a))
