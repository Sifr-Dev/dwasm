#!/usr/bin/env python3
"""Byte-array vector gate (0.67). The count shape and the sum shape over a byte array are the two kernels where clang
vectorises and this compiler does not. Every case is compiled by the D compiler and the Python reference, the two modules
must be byte identical, wasm-tools validate must be clean, the run output must match, and the last column says whether the
module uses an i8x16 opcode (0xFD prefix with an opcode in the 0x60-0x6F range or a lane widening op), which is the point
of the gate: correctness now, and the vector path visible when it lands.

Edge cases: a length that is not a multiple of 16, a length under 16, zero iterations, signedness (u8 compares unsigned
above 128, i8 compares signed), an all-ones array, an all-zeros array, a threshold at both ends of the range, a negative
threshold written with a leading minus, and a sum that starts from a literal offset. 0.68.1 gives the sum shape the same
scalar tail the count shape got in 0.67.2, so any literal length takes the vector path and the last whole sixteen runs
widened. usage: bytesimd.py [--require-vector]"""
import os, subprocess, sys
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); os.chdir(root)
REQ = "--require-vector" in sys.argv
def comp(cmd, src): return subprocess.run(cmd, input=src.encode(), capture_output=True)
def run(w, tag):
    p = "/tmp/bs_%s.wasm" % tag; open(p, "wb").write(w)
    r = subprocess.run(["wasmtime", "run", p], capture_output=True); return (r.returncode != 0, r.stdout)
def vec(w):
    """i8x16 opcodes are 0xFD <uleb> with the code at or above 0x60; a plain byte loop has none"""
    i = 0; found = 0
    while i < len(w) - 1:
        if w[i] == 0xFD:
            j = i + 1; val = 0; shift = 0
            while j < len(w) and w[j] & 0x80:
                val |= (w[j] & 0x7F) << shift; shift += 7; j += 1
            if j < len(w): val |= w[j] << shift
            if val >= 0x60: found += 1
        i += 1
    return found
def count(ty, n, cmp, thr, fill):
    return ("memory 2;\narray a: %s[%d];\nfn main() {\n    let i: i32 = 0;\n"
            "    while i < %d {\n        a[i] = %s;\n        i = i + 1;\n    }\n"
            "    let hits: i32 = 0;\n    i = 0;\n    while i < %d {\n        if a[i] %s %d {\n            hits = hits + 1;\n        }\n        i = i + 1;\n    }\n"
            "    print(hits);\n}\n") % (ty, max(n, 1), n, fill, n, cmp, thr)
def total(ty, n, fill):
    return ("memory 2;\narray a: %s[%d];\nfn main() {\n    let i: i32 = 0;\n"
            "    while i < %d {\n        a[i] = %s;\n        i = i + 1;\n    }\n"
            "    let s: i32 = 0;\n    i = 0;\n    while i < %d {\n        s = s + a[i];\n        i = i + 1;\n    }\n"
            "    print(s);\n}\n") % (ty, max(n, 1), n, fill, n)
def total_from(ty, n, start, fill):
    return ("memory 2;\narray a: %s[%d];\nfn main() {\n    let i: i32 = 0;\n"
            "    while i < %d {\n        a[i] = %s;\n        i = i + 1;\n    }\n"
            "    let s: i32 = 0;\n    i = %d;\n    while i < %d {\n        s = s + a[i];\n        i = i + 1;\n    }\n"
            "    print(s);\n}\n") % (ty, max(n, 1), n, fill, start, n)
P = [("u8 1000 >= 128", count("u8", 1000, ">=", 128, "(i * 7 + 13) / 3")),
     ("u8 17 >= 128 not a multiple of 16", count("u8", 17, ">=", 128, "i * 15")),
     ("u8 15 >= 128 under 16", count("u8", 15, ">=", 128, "i * 17")),
     ("u8 16 >= 128 exactly 16", count("u8", 16, ">=", 128, "i * 16")),
     ("u8 0 zero iterations", count("u8", 0, ">=", 128, "0"), False),
     ("i8 1000 >= 0 signed", count("i8", 1000, ">=", 0, "(i * 7 + 13) / 3")),
     ("i8 1000 < 0 signed", count("i8", 1000, "<", 0, "(i * 7 + 13) / 3"), False),
     ("u8 64 >= 0 all ones", count("u8", 64, ">=", 0, "255")),
     ("u8 64 >= 1 all zeros", count("u8", 64, ">=", 1, "0")),
     ("u8 33 >= 255 threshold at the top", count("u8", 33, ">=", 255, "i * 8")),
     ("i8 64 >= 0 signed vector length", count("i8", 64, ">=", 0, "(i * 7 + 13) / 3")),
     ("i8 64 >= -1 signed threshold", count("i8", 64, ">=", -1, "(i * 7 + 13) / 3")),
     ("i8 17 >= -5 not a multiple of 16", count("i8", 17, ">=", -5, "i * 11 - 40")),
     ("u8 1000 sum", total("u8", 1000, "(i * 7 + 13) / 3")),
     ("i8 1000 sum signed", total("i8", 1000, "(i * 7 + 13) / 3")),
     ("u8 19 sum not a multiple of 16", total("u8", 19, "i * 13")),
     ("i8 19 sum not a multiple of 16 signed", total("i8", 19, "i * 11 - 40")),
     ("u8 15 sum under 16", total("u8", 15, "i * 5 + 3")),
     ("i8 15 sum under 16 signed", total("i8", 15, "(i * 11 + 3) / 2")),
     ("u8 40 sum from three", total_from("u8", 40, 3, "(i * 7 + 13) / 3")),
     ("i8 21 sum from five signed", total_from("i8", 21, 5, "(i * 9 + 7) / 3")),
     ("u8 64 sum vector length", total("u8", 64, "(i * 7 + 13) / 3")),
     ("i8 64 sum vector length signed", total("i8", 64, "(i * 7 + 13) / 3"))]
bad = vecmods = 0
want_total = sum(1 for c in P if len(c) <= 2 or c[2])
for case in P:
    name, src = case[0], case[1]
    want = case[2] if len(case) > 2 else True
    d = comp(["wasmtime", "run", "dist/dwc.wasm"], src); p = comp([sys.executable, "tools/pydwc.py"], src)
    if d.returncode or p.returncode:
        bad += 1; print("FAIL compile %-38s D %d %s | P %d %s" % (name, d.returncode, d.stdout[:100], p.returncode, p.stdout[:100])); continue
    if d.stdout != p.stdout:
        bad += 1; print("FAIL bytes differ %-32s" % name); continue
    rd, rp = run(d.stdout, "d"), run(p.stdout, "p")
    if rd != rp or rd[0]:
        bad += 1; print("FAIL behaviour %-34s %s %s" % (name, rd, rp)); continue
    v = subprocess.run(["wasm-tools", "validate", "/tmp/bs_d.wasm"], capture_output=True)
    if v.returncode:
        bad += 1; print("FAIL validate %-34s %s" % (name, v.stderr[:100])); continue
    nv = vec(d.stdout)
    if want:
        vecmods += 1 if nv else 0
    elif nv:
        bad += 1; print("FAIL expected scalar, got vector=%-3d %s" % (nv, name)); continue
    print("ok %-38s out=%-12r vector=%d" % (name, rd[1], nv))
print("bytesimd: %d cases, byte identical, validate clean, %d failures, %d of %d expected-vector modules use a vector opcode, %d scalar cases%s"
      % (len(P), bad, vecmods, want_total, len(P) - want_total, "" if not REQ else " (--require-vector: every expected case must)"))
if REQ and vecmods != want_total: bad += 1
sys.exit(1 if bad else 0)
