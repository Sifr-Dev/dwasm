#!/usr/bin/env python3
"""Compile-time evaluation of a call whose arguments are constants.

A call to a function that returns one i32 or i64, where every argument is a constant expression, is
evaluated by the compiler and replaced by the literal it returns. This is folding, not codegen: the
program that runs is shorter, the function is no longer called at all, and if nothing else calls it
it is not emitted either.

The rules, the same in compiler/src/04_check.dw (ce_*) and reference/dwasm/codegen.py (_Ceval):

  value types   i32 and i64 only. A float anywhere in the body or the arguments is not evaluated.
  statements    block, let, assign, if, while, return and an expression statement. A print, an array
                read or write, a two-result let, or anything else stops the evaluation.
  expressions   literals, names, unary - and !, every binary operator, a cast between i32 and i64,
                the five i32 bit built-ins, and a call that is itself evaluable. A name that is not a
                local of the function being evaluated (a global, a struct field) stops it.
  traps         a division by zero, or the minimum value divided by -1, stops the evaluation, so the
                call stays in the program and traps where it always did.
  budget        one step per statement and per expression node, plus one per loop iteration, 1,000,000
                steps and 64 nested calls per call site. A function that does more is not evaluated,
                so the compiler cannot hang on a call that would not finish.

What this gate asks for, in order:

  identical   the two compilers agree byte for byte, the module validates, and it prints what the
              same program prints when the call is not evaluated
  exact       the module is byte for byte the module of the same program with the answer written in
              place of the call: the call is gone, and so is the function nothing calls any more
  refusals    a function with a print that runs, an array, a global, a float or a two-result return in
              it is not evaluated, and a call that would divide by zero still traps
  budget      a function whose call cannot finish is not evaluated, and the compiler still finishes
  exhaustive  for every n in 0..25 the folded program prints what the reference interpreter says and
              what the same program prints with the call left in place

usage: ceval.py
"""
import os
import re
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
D = ["wasmtime", "run", "dist/dwc.wasm"]
PY = [sys.executable, "tools/pydwc.py"]
sys.path.insert(0, os.path.join(ROOT, "reference"))
from dwasm.parser import parse            # noqa: E402
from dwasm.check import check             # noqa: E402
from dwasm.interp import run as interp    # noqa: E402

TMP = "/tmp/ceval.wasm"

# ---------------------------------------------------------------- the programs

# a loop, a recursive call and a nested call: three shapes the fold has to reach
SUMTO = """fn sumto(n: i32) -> i32 {
    let i: i32 = 0;
    let s: i32 = 0;
    while i < n {
        s = s + i;
        i = i + 1;
    }
    return s;
}
"""

FIB = """fn fib(n: i32) -> i32 {
    if n < 2 {
        return n;
    }
    return fib(n - 1) + fib(n - 2);
}
"""

# a call inside a call, both bodies too big for the 0.35 inliner, so only the evaluation can fold it
NESTED = """fn sq(x: i32) -> i32 {
    let i: i32 = 0;
    let t: i32 = 0;
    while i < x {
        t = t + x;
        i = i + 1;
    }
    return t;
}
fn cube(x: i32) -> i32 {
    let y: i32 = sq(x);
    return sq(y) * x;
}
"""

# i64 arithmetic through a cast, so the fold has to carry a type as well as a value
WIDE = """fn mix(a: i64, b: i32) -> i64 {
    let t: i64 = a * 1000003;
    let i: i32 = 0;
    while i < b {
        t = t + i64(i) * 7;
        i = i + 1;
    }
    if t < 0 {
        return 0 - t;
    }
    return t;
}
"""

MAIN = "fn main() -> i32 {\n%s    return 0;\n}\n"


def main_print(expr):
    return MAIN % ("    print(%s);\n" % expr)


def main_let(ty, name, expr, call):
    """the same call with the argument in a variable, which is never evaluated"""
    return MAIN % ("    let %s: %s = %s;\n    print(%s);\n" % (name, ty, expr, call))


# ---------------------------------------------------------------- the cases

# a print in a branch that runs, and one in a branch that does not
NOISY = """fn noisy(n: i32) -> i32 {
    if n > 1000000 {
        print(n);
    }
    return n + 1;
}
"""

ARRAY_BODY = """memory 4;
array a: i32[8];
fn touch(n: i32) -> i32 {
    a[0] = n;
    return n + 1;
}
"""

GLOBAL_BODY = """global g: i32 = 7;
fn readg(n: i32) -> i32 {
    let i: i32 = 0;
    let s: i32 = n;
    while i < 2 {
        s = s + g;
        i = i + 1;
    }
    return s;
}
"""

FLOAT_BODY = """fn fl(n: i32) -> i32 {
    let x: f64 = 1.5;
    return n + 1;
}
"""

# a call that would divide by zero: the evaluation must stop and the trap must stay
DIVZERO = """fn dz(n: i32) -> i32 {
    return 100 / (n - n);
}
"""

# a call that cannot finish: the budget stops the evaluation, and the compiler still finishes
SPIN = """fn spin(n: i32) -> i32 {
    let i: i32 = 0;
    while 1 == 1 {
        i = i + 1;
    }
    return i;
}
"""

# over the budget without being infinite: 300,000 iterations is about 1.8 million steps
LONG = """fn long(n: i32) -> i32 {
    let i: i32 = 0;
    while i < 300000 {
        i = i + 1;
    }
    return i;
}
"""

# under the budget: the same shape, evaluated
SHORT = """fn short(n: i32) -> i32 {
    let i: i32 = 0;
    while i < 1000 {
        i = i + 1;
    }
    return i + n;
}
"""

# a two-result function is never evaluated
PAIR = """fn two(n: i32) -> i32, i32 {
    return n, n + 1;
}
"""


# ---------------------------------------------------------------- the helpers


def compile_with(cmd, src):
    return subprocess.run(cmd, input=src.encode(), capture_output=True, timeout=600)


def print_module(module):
    open(TMP, "wb").write(module)
    return subprocess.run(["wasm-tools", "print", TMP], capture_output=True, check=True).stdout.decode()


def validate(module):
    open(TMP, "wb").write(module)
    p = subprocess.run(["wasm-tools", "validate", TMP], capture_output=True)
    return p.returncode == 0, (p.stdout + p.stderr).decode().strip()


def run_module(module):
    open(TMP, "wb").write(module)
    p = subprocess.run(["wasmtime", "run", TMP], capture_output=True, timeout=600)
    return p.returncode, p.stdout


def calls(module):
    """the call instructions in the printed module, so a call that was evaluated is visible"""
    return sum(1 for line in print_module(module).split("\n")
               if re.match(r"\s*(call|return_call)\b", line))


def loops(module):
    return len(re.findall(r"^\s*loop\b", print_module(module), re.M))


def both(src):
    """compile with both compilers; (module, error text)"""
    a = compile_with(D, src)
    b = compile_with(PY, src)
    if a.returncode != 0 or b.returncode != 0:
        return None, "D %r %r / Python %r %r" % (a.stdout[:300], a.stderr[:300],
                                                 b.stdout[:300], b.stderr[:300])
    if a.stdout != b.stdout:
        return None, "bytes differ: D %d, Python %d" % (len(a.stdout), len(b.stdout))
    return a.stdout, ""


def folded_ok(name, src, constant_src, want, bad):
    """a call that must be evaluated, and must leave exactly the constant program behind"""
    d, err = both(src)
    if d is None:
        print("FAIL compile %s: %s" % (name, err))
        return bad + 1
    ok, why = validate(d)
    if not ok:
        print("FAIL validate %s: %s" % (name, why[:200]))
        return bad + 1
    rc, out = run_module(d)
    if rc != 0 or out != want:
        print("FAIL result %s: got %r wanted %r" % (name, out[:120], want))
        return bad + 1
    c, err = both(constant_src)
    if c is None:
        print("FAIL compile %s constant: %s" % (name, err))
        return bad + 1
    if c != d:
        print("FAIL exact %s: %d bytes with the call, %d with the answer written in place"
              % (name, len(d), len(c)))
        return bad + 1
    return bad


def folded_loose(name, src, var_src, want, bad):
    """a call that must be evaluated, where the constant program cannot be written in the source:
    the call has to be gone and the answer has to be right"""
    d, err = both(src)
    if d is None:
        print("FAIL compile %s: %s" % (name, err))
        return bad + 1
    ok, why = validate(d)
    if not ok:
        print("FAIL validate %s: %s" % (name, why[:200]))
        return bad + 1
    rc, out = run_module(d)
    if rc != 0 or out != want:
        print("FAIL result %s: got %r wanted %r" % (name, out[:120], want))
        return bad + 1
    v, err = both(var_src)
    if v is None:
        print("FAIL compile %s variable: %s" % (name, err))
        return bad + 1
    if calls(d) >= calls(v):
        print("FAIL loose %s: %d calls with the constant argument, %d with a variable, so the call "
              "is still there" % (name, calls(d), calls(v)))
        return bad + 1
    return bad


def unfolded_ok(name, src, var_src, bad):
    """a call that must not be evaluated: the module still calls the function, and it answers
    exactly what the same program answers with the argument in a variable"""
    d, err = both(src)
    if d is None:
        print("FAIL compile %s: %s" % (name, err))
        return bad + 1
    ok, why = validate(d)
    if not ok:
        print("FAIL validate %s: %s" % (name, why[:200]))
        return bad + 1
    v, err = both(var_src)
    if v is None:
        print("FAIL compile %s variable: %s" % (name, err))
        return bad + 1
    if calls(d) < calls(v):
        print("FAIL refused %s: %d calls against %d, so the call was evaluated anyway"
              % (name, calls(d), calls(v)))
        return bad + 1
    rc, out = run_module(d)
    rc2, out2 = run_module(v)
    if (rc, out) != (rc2, out2):
        print("FAIL result %s: constant %r / variable %r" % (name, (rc, out[:80]), (rc2, out2[:80])))
        return bad + 1
    return bad


def main():
    bad = 0

    # ---- folds that must happen, and must leave exactly the constant program behind
    bad = folded_ok("sumto", SUMTO + main_print("sumto(100)"), SUMTO + main_print("4950"),
                    b"4950\n", bad)
    bad = folded_ok("fib", FIB + main_print("fib(15)"), FIB + main_print("610"), b"610\n", bad)
    bad = folded_ok("nested", NESTED + main_print("cube(7)"), NESTED + main_print("16807"),
                    b"16807\n", bad)
    bad = folded_ok("nested2", NESTED + main_print("cube(sq(3))"), NESTED + main_print("59049"),
                    b"59049\n", bad)
    bad = folded_ok("in-expr", FIB + main_print("fib(10) + 1"), FIB + main_print("56"), b"56\n", bad)
    bad = folded_ok("short", SHORT + main_print("short(5)"), SHORT + main_print("1005"),
                    b"1005\n", bad)
    # a print in a branch the call never reaches: the evaluation follows the control flow, so this
    # folds, and the module is the one that prints the answer
    bad = folded_ok("print-skipped", NOISY + main_print("noisy(4)"), NOISY + main_print("5"),
                    b"5\n", bad)
    # the i64 case: the answer cannot be written as a plain literal of the same type in the source,
    # so this one is checked for the missing call and the right answer
    bad = folded_loose("wide", WIDE + main_print("mix(3, 4)"), WIDE + main_let("i32", "n", "4", "mix(3, n)"),
                       b"3000051\n", bad)

    # ---- refusals: each keeps the call and answers exactly as the same program with a variable does
    bad = unfolded_ok("print-taken", NOISY + main_print("noisy(2000000)"),
                      NOISY + main_let("i32", "n", "2000000", "noisy(n)"), bad)
    bad = unfolded_ok("array-body", ARRAY_BODY + main_print("touch(4)"),
                      ARRAY_BODY + main_let("i32", "n", "4", "touch(n)"), bad)
    bad = unfolded_ok("global-body", GLOBAL_BODY + main_print("readg(4)"),
                      GLOBAL_BODY + main_let("i32", "n", "4", "readg(n)"), bad)
    bad = unfolded_ok("float-body", FLOAT_BODY + main_print("fl(4)"),
                      FLOAT_BODY + main_let("i32", "n", "4", "fl(n)"), bad)
    bad = unfolded_ok("pair", PAIR + MAIN % ("    let a, b = two(4);\n    print(a + b);\n",),
                      PAIR + MAIN % ("    let n: i32 = 4;\n    let a, b = two(n);\n"
                                     "    print(a + b);\n",), bad)
    bad = unfolded_ok("long", LONG + main_print("long(0)"),
                      LONG + main_let("i32", "n", "0", "long(n)"), bad)

    # a division by zero in the body: not evaluated, and the trap is still there
    d, err = both(DIVZERO + main_print("dz(4)"))
    if d is None:
        bad += 1
        print("FAIL compile divzero: %s" % err)
    else:
        rc, _out = run_module(d)
        if rc == 0:
            bad += 1
            print("FAIL trap divzero: the program did not trap, so the division was folded away")
        v, err = both(DIVZERO + main_let("i32", "n", "4", "dz(n)"))
        if v is not None and calls(d) < calls(v):
            bad += 1
            print("FAIL refused divzero: the call was evaluated anyway")

    # the budget: a call that cannot finish must not hang the compiler, and the call must stay
    t0 = time.time()
    d, err = both(SPIN + main_print("spin(0)"))
    spent = time.time() - t0
    if d is None:
        bad += 1
        print("FAIL compile spin: %s" % err)
    else:
        if loops(d) == 0:
            bad += 1
            print("FAIL budget spin: the loop is gone, so the call was evaluated and the function "
                  "was dropped")
        if spent > 120:
            bad += 1
            print("FAIL budget spin: the compiler took %.1f s, the step budget is not stopping it"
                  % spent)

    # ---- exhaustive: every n in 0..25, against the interpreter and against the unfolded program
    for n in range(0, 26):
        folded = FIB + main_print("fib(%d)" % n)
        plain = FIB + main_let("i32", "n", str(n), "fib(n)")
        want = interp(check(parse(folded)))
        d, err = both(folded)
        if d is None:
            bad += 1
            print("FAIL compile fib(%d): %s" % (n, err))
            continue
        rc, out = run_module(d)
        if rc != 0 or out.decode() != want:
            bad += 1
            print("FAIL interpreter fib(%d): module %r, interpreter %r" % (n, out[:80], want))
            continue
        p, err = both(plain)
        if p is None:
            bad += 1
            print("FAIL compile plain fib(%d): %s" % (n, err))
            continue
        rc2, out2 = run_module(p)
        if (rc, out) != (rc2, out2):
            bad += 1
            print("FAIL unfolded fib(%d): folded %r, unfolded %r" % (n, out[:80], out2[:80]))

    print("ceval: 8 folds, 6 refusals, 2 traps and budgets, 26 exhaustive values, %d failures" % bad)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
