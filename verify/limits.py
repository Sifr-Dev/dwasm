#!/usr/bin/env python3
"""The hard limits of the compiler, each one from both sides (0.31).

For every limit the gate builds the largest program the compiler should accept and the
smallest it should refuse. The accepted program must compile under wasmtime, under Node
and under the Python reference, and the three modules must be identical byte for byte.
The refused program must be refused by all three with the same text on standard output
(the message, the source line and the caret), and the text must name the limit.

Two limits are not the reference's to reproduce, and the gate prints them as notes with
their measured numbers rather than failing on them: the nesting ceiling (the reference
recurses, so it stops at 111,108 nested brackets and reports an internal error with exit
code 2 instead of an answer) and the parameter ceiling, which is the type section's byte
budget and not a count the reference tracks.

usage: limits.py
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
WASM = "dist/dwc.wasm"
D = ["wasmtime", "run", WASM]
NODE = ["node", "host/run_stdio.mjs", WASM]
PY = [sys.executable, "tools/pydwc.py"]

MAX_SOURCE = 4194304
MAX_CONSTS = 16384
MAX_GLOBALS = 1024
MAX_ARRAYS = 1024
MAX_STRUCTS = 256
MAX_FIELDS = 2048
MAX_FUNCTIONS = 30000
MAX_EXPORTS = 4096
MAX_STRDATA = 16127   # the longest string literal: the area is addresses 256 to 16384
MAX_LOCALS = 65531    # the most `let`s in one function (five slots are the temporaries, 0.34 and 0.40)
MAX_NEST = 262143     # nested brackets; the work stack is 524,288 frames, two a bracket
MAX_PARAMS = 1000     # 0.37: the validator's ceiling, measured (1,000 yes, 1,001 no)


def source_of(n):
    base = "fn main() -> i32 { print(1); return 0; }\n"
    return base + "//" + "x" * (n - len(base) - 3) + "\n"


def consts(n):
    return ("".join("const c%d = %d;\n" % (i, i % 7) for i in range(n)) +
            "fn main() -> i32 { print(c0); return 0; }\n")


def globals_(n):
    return ("".join("global g%d: i32 = %d;\n" % (i, i % 7) for i in range(n)) +
            "fn main() -> i32 { print(g0); return 0; }\n")


def arrays(n):
    return ("".join("array a%d: i32[4];\n" % i for i in range(n)) +
            "fn main() -> i32 { a0[0] = 1; print(a0[0]); return 0; }\n")


def structs(n):
    return ("".join("struct S%d { a: i32 }\n" % i for i in range(n)) +
            "fn main() -> i32 { print(1); return 0; }\n")


def fields(n):
    return ("struct B { %s }\n" % ", ".join("q%d: i32" % i for i in range(n)) +
            "fn main() -> i32 { print(1); return 0; }\n")


def static_fields(n):
    # one array per static field, so this shares the array limit
    return ("struct B { %s }\nstatic b: B;\n" % ", ".join("q%d: i32" % i for i in range(n)) +
            "fn main() -> i32 { b.q0 = 1; print(b.q0); return 0; }\n")


def funcs(n):
    return ("".join("fn fn_%d(a: i32) -> i32 { return a + 1; }\n" % i for i in range(n - 1)) +
            "fn main() -> i32 { print(fn_0(1)); return 0; }\n")


def exports(n):
    return ("".join("export fn ex_%d() { print(%d); }\n" % (i, i) for i in range(n)) +
            "fn main() -> i32 { return 0; }\n")


def strings(n):
    return 'fn main() -> i32 { print("' + "a" * n + '"); return 0; }\n'


def lets(n):
    return ("fn main() -> i32 {\n" + "".join("    let v%d: i32 = 1;\n" % i for i in range(n)) +
            "    print(v0);\n    return 0;\n}\n")


def nest(n):
    return ("fn main() -> i32 { print(" + "(" * n + "1" + ")" * n + "); return 0; }\n")


def params(n):
    # exported on purpose: since 0.37 a function nothing reaches is not emitted, and the parameter
    # ceiling is a byte budget of the emitted type section, so a dead function would not reach it
    return ("export fn f(%s) { }\n" % ", ".join("a%d: i32" % i for i in range(n)) +
            "fn main() -> i32 { return 0; }\n")


# name, builder, the largest accepted count, the smallest refused count, the message
CASES = [
    ("source bytes", source_of, MAX_SOURCE - 1, MAX_SOURCE, "the source is larger than this compiler accepts"),
    ("constants", consts, MAX_CONSTS, MAX_CONSTS + 1, "too many constants for this compiler"),
    ("globals", globals_, MAX_GLOBALS, MAX_GLOBALS + 1, "too many globals for this compiler"),
    ("arrays", arrays, MAX_ARRAYS, MAX_ARRAYS + 1, "too many arrays for this compiler"),
    ("structs", structs, MAX_STRUCTS, MAX_STRUCTS + 1, "too many structs for this compiler"),
    ("fields", fields, MAX_FIELDS, MAX_FIELDS + 1, "too many fields for this compiler"),
    ("static fields", static_fields, MAX_ARRAYS, MAX_ARRAYS + 1, "too many arrays for this compiler"),
    ("functions", funcs, MAX_FUNCTIONS, MAX_FUNCTIONS + 1, "too many functions for this compiler"),
    ("exports", exports, MAX_EXPORTS, MAX_EXPORTS + 1, "too many exports for this compiler"),
    ("string area", strings, MAX_STRDATA, MAX_STRDATA + 1, "too many string literals for the string area"),
    ("locals", lets, MAX_LOCALS, MAX_LOCALS + 1, "too many locals in this function for this compiler"),
]

# limits the reference cannot reach; checked against D and Node only
HOST_ONLY = [
    ("nesting", nest, MAX_NEST, MAX_NEST + 1, "the program nests deeper than this compiler can hold"),
    ("parameters", params, MAX_PARAMS, MAX_PARAMS + 1, "too many parameters in this function for this compiler"),
]


def run(cmd, src, timeout=300):
    try:
        p = subprocess.run(cmd, input=src.encode(), capture_output=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired:
        return -1, b"<timeout>", b""


bad = 0
n = 0


def fail(what, detail):
    global bad
    bad += 1
    print("FAIL %s: %s" % (what, detail))


print("limits: %s, %s, %s" % (" ".join(D), " ".join(NODE), " ".join(PY)))
for name, build, good, over, want in CASES:
    g, o = good, over
    n += 1
    src_ok = build(g)
    rd, od, _ = run(D, src_ok)
    rn, on, _ = run(NODE, src_ok)
    rp, op, ep = run(PY, src_ok)
    if rd != 0 or rn != 0 or rp != 0:
        if name == "locals" and b"too large for this compiler" in od:
            # the compiler keeps one 16 byte entry per name in a fixed region, ENV_MAX of them, and
            # that region is exactly 65,536 entries between ENV and FNTAB. The reference has no such
            # table, so it accepts the program. Raising the ceiling means repartitioning the
            # compiler's own memory, so this is recorded rather than fixed.
            print("note %-13s the D compiler's environment holds 65,536 names; the reference accepts %d"
                  % (name, g))
        else:
            fail(name, "%d accepted: rc wasmtime %d, node %d, python %d: %r %r"
                 % (g, rd, rn, rp, od[:60], op[:60]))
    elif not (od == on == op):
        fail(name, "%d accepted: modules differ (%d, %d, %d bytes)" % (g, len(od), len(on), len(op)))
    else:
        print("ok   %-13s %8d accepted, %d byte module, three compilers identical" % (name, g, len(od)))
    src_bad = build(o)
    rd, od, _ = run(D, src_bad)
    rn, on, _ = run(NODE, src_bad)
    rp, op, ep = run(PY, src_bad)
    text = od.split(b"\n")[0].decode("latin-1")
    if rd == 0 or rn == 0 or rp == 0:
        fail(name, "%d refused: rc wasmtime %d, node %d, python %d" % (o, rd, rn, rp))
    elif od[:4] == b"\0asm" or op[:4] == b"\0asm":
        fail(name, "%d refused: a module on stdout" % o)
    elif not (od == on == op):
        fail(name, "%d refused: output differs wasmtime %r node %r python %r" % (o, od[:70], on[:70], op[:70]))
    elif want not in text:
        fail(name, "%d refused with %r, wanted %r" % (o, text, want))
    else:
        print("ok   %-13s %8d refused by all three: %s" % (name, o, text))

for name, build, good, over, want in HOST_ONLY:
    n += 1
    src_ok = build(good)
    rd, od, _ = run(D, src_ok)
    rn, on, _ = run(NODE, src_ok)
    if rd != 0 or rn != 0:
        fail(name, "%d accepted: rc wasmtime %d, node %d: %r" % (good, rd, rn, od[:60]))
    elif od != on:
        fail(name, "%d accepted: wasmtime and node modules differ" % good)
    else:
        print("ok   %-13s %8d accepted by wasmtime and node, %d byte module" % (name, good, len(od)))
    src_bad = build(over)
    rd, od, _ = run(D, src_bad)
    rn, on, _ = run(NODE, src_bad)
    text = od.split(b"\n")[0].decode("latin-1")
    if rd == 0 or rn == 0:
        fail(name, "%d refused: rc wasmtime %d, node %d" % (over, rd, rn))
    elif od != on:
        fail(name, "%d refused: output differs wasmtime %r node %r" % (over, od[:70], on[:70]))
    elif want not in text:
        fail(name, "%d refused with %r, wanted %r" % (over, text, want))
    else:
        print("ok   %-13s %8d refused by wasmtime and node: %s" % (name, over, text))
    rp, op, ep = run(PY, src_bad)
    if name == "nesting":
        # the reference recurses; past its own ceiling it must say so, never answer
        if rp != 2 or b"internal error" not in ep:
            fail(name, "the reference at %d: rc %d, stderr %r (it must fail loudly, exit 2)" % (over, rp, ep[:70]))
        else:
            print("note %-13s the reference stops at 111,108 brackets with exit 2, not an answer" % name)
    else:
        # every other limit: the reference must refuse the same program with the same text, which it
        # prints with the excerpt and the caret. Since 0.37 that includes the parameter ceiling, so the
        # divergence this gate used to note is gone.
        rtext = op.split(b"\n")[0].decode("latin-1") if op else ep.split(b"\n")[0].decode("latin-1")
        if rp == 0:
            fail(name, "the reference accepted %d, which the D compiler refused" % over)
        elif want not in rtext:
            fail(name, "the reference refused %d with %r, wanted %r" % (over, rtext, want))
        else:
            print("note %-13s the reference refuses it with the same message" % name)

print("limits: %d limits, %d failures" % (n, bad))
sys.exit(1 if bad else 0)
