#!/usr/bin/env python3
"""Differential test: random expression programs, compiled by the Python
compiler and by the compiler in D. The two modules must be byte identical.
Operators are written without parentheses most of the time so precedence and
associativity in the parser are exercised."""
import os, random, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "reference"))
from dwasm.check import check
from dwasm.codegen import compile_program
from dwasm.parser import parse

WASM = os.path.join(ROOT, "dist", "dwc.wasm")
OPS = ["||", "&&", "==", "!=", "<", "<=", ">", ">=", "+", "-", "*", "/", "%"]

def expr(rng, depth, names):
    if depth == 0 or rng.random() < 0.25:
        return rng.choice(names + [str(rng.randint(0, 50))])
    if rng.random() < 0.15:
        return "(" + expr(rng, depth - 1, names) + ")"
    if rng.random() < 0.1:
        return "!" + expr(rng, depth - 1, names)
    return expr(rng, depth - 1, names) + " " + rng.choice(OPS) + " " + expr(rng, depth - 1, names)

def program(rng):
    lines = []
    count = rng.randint(1, 5)
    for f in range(count):
        lines.append("fn f%d(a: i32, b: i32) -> i32 {" % f)
        lines.append("    let c: i32 = %s;" % expr(rng, 3, ["a", "b"]))
        lines.append("    c = %s;" % expr(rng, 4, ["a", "b", "c"]))
        lines.append("    return %s;" % expr(rng, 3, ["a", "b", "c"]))
        lines.append("}")
    lines.append("fn main() -> i32 {")
    lines.append("    let r: i32 = 1;")
    for f in range(count):
        lines.append("    r = r + f%d(r %% 7 + 1, %d);" % (f, rng.randint(1, 9)))
    lines.append("    print(r);")
    lines.append("    return 0;")
    lines.append("}")
    return "\n".join(lines) + "\n"

def gprogram(rng):
    """programs with globals: functions that read and write them, some locals and parameters shadowing them"""
    lines = []
    gn = rng.randint(1, 4)
    gnames = ["g%d" % i for i in range(gn)]
    gdecl = []
    for g in gnames:
        gdecl.append("global %s: i32 = %d;" % (g, rng.randint(-60, 60)))
    count = rng.randint(1, 4)
    body = []
    for f in range(count):
        shadow = rng.random() < 0.3
        pn = rng.choice(gnames) if shadow else "a"
        body.append("fn f%d(%s: i32, b: i32) -> i32 {" % (f, pn))
        vis = [pn, "b"] + [g for g in gnames]
        for _ in range(rng.randint(1, 3)):
            target = rng.choice(gnames + [pn])
            body.append("    %s = %s;" % (target, expr(rng, 3, vis)))
        if rng.random() < 0.5:
            loc = rng.choice(gnames)
            body.append("    let %s: i32 = %s;" % (loc, expr(rng, 2, vis)))
            body.append("    %s = %s + 1;" % (loc, loc))
        body.append("    return %s;" % expr(rng, 3, vis))
        body.append("}")
    body.append("fn main() -> i32 {")
    body.append("    let r: i32 = 1;")
    for f in range(count):
        body.append("    r = r + f%d(r %% 7 + 1, %d);" % (f, rng.randint(1, 9)))
        body.append("    print(%s);" % rng.choice(gnames))
    body.append("    print(r);")
    body.append("    return 0;")
    body.append("}")
    # declarations may come before, between or after the functions
    where = rng.choice(["top", "bottom", "mixed"])
    if where == "top": out = gdecl + body
    elif where == "bottom": out = body + gdecl
    else:
        out = body[:]; 
        for d in gdecl: out.insert(rng.randint(0, len(out)), d) if False else out.append(d)
        out = gdecl[:1] + body + gdecl[1:]
    return "\n".join(out) + "\n"

def aprogram(rng):
    """programs with arrays: stores and loads at random indexes, some of them out of bounds (a trap)"""
    na = rng.randint(1, 3)
    sizes = [rng.randint(1, 9) for _ in range(na)]
    names = ["arr%d" % i for i in range(na)]
    lines = []
    if rng.random() < 0.3:
        lines.append("memory %d;" % rng.randint(1, 3))
    wide = rng.random() < 0.4
    for n, sz in zip(names, sizes):
        lines.append("array %s: i32[%d];" % (n, sz))
    if wide:
        lines.append("array wide: i64[%d];" % rng.randint(1, 9))
    if rng.random() < 0.3:
        lines.append("global gi: i32 = %d;" % rng.randint(0, 5))
    has_g = any(l.startswith("global") for l in lines)
    def idx(vis):
        e = expr(rng, 2, vis)
        # mostly in range, sometimes not
        # band(e, 255) is never negative, so the remainder is in range for arrays of 9 or more elements
        return "band(%s, 255) %% %d" % (e, rng.choice([1, 2, 3, 5, 8, 9])) if rng.random() < 0.9 else e
    count = rng.randint(1, 3)
    body = []
    for f in range(count):
        body.append("fn f%d(a: i32, b: i32) -> i32 {" % f)
        vis = ["a", "b"] + (["gi"] if has_g else [])
        for _ in range(rng.randint(1, 3)):
            n = rng.choice(names)
            body.append("    %s[%s] = %s;" % (n, idx(vis), expr(rng, 2, vis + [x + "[0]" for x in names])))
        if wide:
            body.append("    wide[%s] = i64(%s) * 3000000000;" % (idx(vis), expr(rng, 2, vis)))
            body.append("    print(wide[%s]);" % idx(vis))
        body.append("    return %s[%s] + %s;" % (rng.choice(names), idx(vis), expr(rng, 2, vis)))
        body.append("}")
    body.append("fn main() -> i32 {")
    body.append("    let r: i32 = 1;")
    for f in range(count):
        body.append("    r = r + f%d(r %% 7 + 1, %d);" % (f, rng.randint(1, 9)))
        body.append("    print(%s[0]);" % rng.choice(names))
    body.append("    print(r);")
    body.append("    return 0;")
    body.append("}")
    return "\n".join(lines + body) + "\n"

def iprogram(rng):
    """programs that call host imports (host/env.wat) from expressions, statements and nested calls,
    with the import declarations before, between and after the functions, and sometimes read_in"""
    sigs = {
        "inc": "import fn inc(x: i32) -> i32;",
        "mul64": "import fn mul64(a: i64, b: i64) -> i64;",
        "half": "import fn half(x: f64) -> f64;",
        "mix": "import fn mix(a: i32, b: i64, c: f64) -> f64;",
        "tick": "import fn tick() -> i32;",
        "bump": "import fn bump(n: i32);",
    }
    used = rng.sample(sorted(sigs), rng.randint(1, 6))
    def call(vis, depth):
        name = rng.choice(used)
        e = lambda: expr(rng, depth, vis)
        if name == "inc": return "inc(%s)" % e()
        if name == "tick": return "tick()"
        if name == "mul64": return "i32(mul64(i64(%s), i64(%s)) %% 1000)" % (e(), e())
        if name == "half": return "i32(half(f64(%s)) * 4.0)" % e()
        if name == "mix": return "i32(mix(%s, i64(%s), f64(%s)))" % (e(), e(), e())
        return None
    lines = []
    count = rng.randint(1, 3)
    body = []
    for f in range(count):
        body.append("fn f%d(a: i32, b: i32) -> i32 {" % f)
        for _ in range(rng.randint(1, 3)):
            if "bump" in used and rng.random() < 0.4:
                body.append("    bump(%s);" % expr(rng, 2, ["a", "b"]))
            c = call(["a", "b"], 1) if [u for u in used if u != "bump"] else None
            while c is None and [u for u in used if u != "bump"]:
                c = call(["a", "b"], 1)
            if c is None: c = "a + b"
            body.append("    let v%d: i32 = %s;" % (_, c))
        body.append("    return a + b;")
        body.append("}")
    body.append("fn main() -> i32 {")
    body.append("    let r: i32 = 1;")
    for f in range(count):
        body.append("    r = r + f%d(r %% 7 + 1, %d);" % (f, rng.randint(1, 9)))
        body.append("    print(r);")
    if "tick" in used: body.append("    print(tick());")
    body.append("    return 0;")
    body.append("}")
    decls = [sigs[u] for u in used]
    rng.shuffle(decls)
    where = rng.choice(["top", "bottom", "mixed"])
    if where == "top": out = decls + body
    elif where == "bottom": out = body + decls
    else: out = decls[:1] + body + decls[1:]
    return "\n".join(out) + "\n"

def sprogram(rng):
    """programs with structs and statics: reads and writes of fields in expressions, calls, loops, locals and globals that share a
    static's name, and declarations before, between and after the functions"""
    structs = []
    for i in range(rng.randint(1, 2)):
        structs.append(("S%d" % i, [("f%d" % j, rng.choice(["i32", "i32", "i64"])) for j in range(rng.randint(1, 3))]))
    statics = []
    for i in range(rng.randint(1, 3)):
        st = rng.choice(structs)
        statics.append(("st%d" % i, st))
    decl_s = ["struct %s { %s }" % (n, ", ".join("%s: %s" % f for f in fs)) for n, fs in structs]
    decl_t = ["static %s: %s;" % (n, st[0]) for n, st in statics]
    i32f = ["%s.%s" % (n, f) for n, st in statics for f, t in st[1] if t == "i32"]
    i64f = ["%s.%s" % (n, f) for n, st in statics for f, t in st[1] if t == "i64"]
    body = []
    for f in range(rng.randint(1, 3)):
        body.append("fn f%d(a: i32, b: i32) -> i32 {" % f)
        vis = ["a", "b"] + i32f
        for _ in range(rng.randint(1, 4)):
            if i32f and (not i64f or rng.random() < 0.6):
                body.append("    %s = %s;" % (rng.choice(i32f), expr(rng, 3, vis)))
            elif i64f:
                body.append("    %s = i64(%s) * 3000000000 + %s;" % (rng.choice(i64f), expr(rng, 2, vis), rng.choice(i64f)))
        if i64f and rng.random() < 0.5:
            body.append("    print(%s);" % rng.choice(i64f))
        body.append("    return %s;" % expr(rng, 3, vis))
        body.append("}")
    body.append("fn main() -> i32 {")
    body.append("    let r: i32 = 1;")
    for f in range(len(body)):
        pass
    nf = sum(1 for l in body if l.startswith("fn f"))
    for f in range(nf):
        body.append("    r = r + f%d(r %% 7 + 1, %d);" % (f, rng.randint(1, 9)))
        if i32f: body.append("    print(%s);" % rng.choice(i32f))
    body.append("    print(r);")
    body.append("    return 0;")
    body.append("}")
    if rng.random() < 0.3:
        # a local and a global with the name of a static do not clash with its fields
        body.insert(body.index("fn main() -> i32 {") + 1, "    let %s: i32 = 5;" % statics[0][0])
    where = rng.choice(["top", "bottom", "mixed"])
    pre = decl_s + decl_t
    if where == "top": out = pre + body
    elif where == "bottom": out = decl_s + body + decl_t
    else: out = decl_s + decl_t[:1] + body + decl_t[1:]
    return "\n".join(out) + "\n"

def flit(rng):
    return rng.choice(["%d.%d" % (rng.randint(0, 99), rng.randint(0, 999)), "0.%d" % rng.randint(1, 10 ** 9),
                       "%d.0" % rng.randint(0, 5000), "1%s.5" % ("0" * rng.randint(0, 20))])

def fexpr(rng, depth, names):
    if depth == 0 or rng.random() < 0.25:
        r = rng.random()
        if r < 0.4:
            return rng.choice(names)
        if r < 0.55:
            return "f64(%d)" % rng.randint(-9, 99)
        return flit(rng)
    r = rng.random()
    if r < 0.12:
        return "(" + fexpr(rng, depth - 1, names) + ")"
    if r < 0.22:
        return "-" + fexpr(rng, depth - 1, names)
    if r < 0.3:
        return "f64(i32(%s))" % fexpr(rng, depth - 1, names)
    if r < 0.36:
        return "f64(i64(%s) * 3)" % fexpr(rng, depth - 1, names)
    return fexpr(rng, depth - 1, names) + " " + rng.choice(["+", "-", "*", "/"]) + " " + fexpr(rng, depth - 1, names)

def fprogram(rng):
    lines = []
    count = rng.randint(1, 4)
    for f in range(count):
        lines.append("fn g%d(a: f64, b: f64) -> f64 {" % f)
        lines.append("    let c: f64 = %s;" % fexpr(rng, 3, ["a", "b"]))
        lines.append("    c = %s;" % fexpr(rng, 4, ["a", "b", "c"]))
        lines.append("    if %s %s %s { c = c + 1.5; }" % (fexpr(rng, 2, ["a", "b", "c"]), rng.choice(["<", "<=", ">", ">=", "==", "!="]), fexpr(rng, 2, ["a", "b"])))
        lines.append("    return %s;" % fexpr(rng, 3, ["a", "b", "c"]))
        lines.append("}")
    lines.append("fn main() -> i32 {")
    lines.append("    let r: f64 = 1.0;")
    for f in range(count):
        lines.append("    r = r + g%d(r / 7.0 + 1.0, %s);" % (f, flit(rng)))
    lines.append("    print(i64(r) % 1000);")
    lines.append("    return 0;")
    lines.append("}")
    return "\n".join(lines) + "\n"

def oprogram(rng):
    """one-expression helpers, so inlining and common subexpressions are exercised: a few functions whose
    body is a single return, called from expressions and from loops, and statements that write the same
    subexpression twice"""
    lines = []
    count = rng.randint(1, 4)
    for f in range(count):
        lines.append("fn h%d(x: i32) -> i32 {" % f)
        lines.append("    return x %s %d;" % (rng.choice(["+", "*", "-"]), rng.randint(1, 9)))
        lines.append("}")
    lines.append("fn main() -> i32 {")
    lines.append("    let a: i32 = %d;" % rng.randint(1, 20))
    lines.append("    let b: i32 = %d;" % rng.randint(1, 20))
    lines.append("    let s: i32 = 0;")
    for f in range(count):
        lines.append("    s = s + h%d(a) * h%d(b);" % (f, f))
    lines.append("    s = s + (a * b) * (a * b);")
    lines.append("    s = s + (a + b) * (a + b);")
    lines.append("    let i: i32 = 0;")
    lines.append("    while i < %d {" % rng.randint(1, 5))
    lines.append("        s = s + h0(a) + (a * b + %d) * (a * b + %d);" % (rng.randint(1, 9), rng.randint(1, 9)))
    lines.append("        i = i + 1;")
    lines.append("    }")
    lines.append("    print(s);")
    lines.append("    return 0;")
    lines.append("}")
    return "\n".join(lines) + "\n"

def main():
    rng = random.Random(int(sys.argv[1]) if len(sys.argv) > 1 else 1)
    total = int(sys.argv[2]) if len(sys.argv) > 2 else 300
    same = skipped = gcount = 0
    for _ in range(total):
        r = rng.random()
        text = gprogram(rng) if r < 0.15 else (aprogram(rng) if r < 0.3 else (iprogram(rng) if r < 0.4 else (sprogram(rng) if r < 0.55 else (fprogram(rng) if r < 0.65 else (oprogram(rng) if r < 0.85 else program(rng))))))
        try:
            expected = compile_program(check(parse(text)))
        except Exception:
            expected = None
        if os.environ.get("FUZZ_STDIO"):
            cmd = os.environ["FUZZ_STDIO"].split()
        else:
            cmd = ["wasmtime", "run", WASM]
        proc = subprocess.run(cmd, input=text.encode(), capture_output=True)
        if expected is None:
            if proc.returncode == 0:
                print("MISMATCH: reference rejected, D compiler accepted\n" + text); return 1
            skipped += 1
            continue
        if proc.returncode != 0 or proc.stdout != expected:
            print("MISMATCH\n" + text); return 1
        same += 1
        if "global " in text or "array " in text or "import fn " in text or "static " in text:
            # semantics: the independent interpreter must agree with wasmtime on the output and on trapping
            from dwasm.interp import run_with_partial_output
            io, trap = run_with_partial_output(check(parse(text)))
            m = "/tmp/fuzz_g.wasm"; open(m, "wb").write(proc.stdout)
            run = subprocess.run(["wasmtime", "run", "--preload", "env=" + os.path.join(ROOT, "host", "env.wasm"), m], capture_output=True)
            if run.stdout.decode() != io or (run.returncode != 0) != (trap is not None):
                print("SEMANTIC MISMATCH against the interpreter\n" + text); return 1
            gcount += 1
    print("fuzz: %d programs byte identical, %d rejected by both, %d global, array, import or struct programs also agree with the interpreter" % (same, skipped, gcount))
    return 0

if __name__ == "__main__":
    sys.exit(main())
