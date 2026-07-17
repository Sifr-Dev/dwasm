#!/usr/bin/env python3
"""Float literal conversion against the Python reference.

Programs full of f64 literals are compiled by the compiler in D and by the
reference compiler. Python's float() is correctly rounded, so the two modules
must be byte identical. The literals include random decimals, exact midpoints
between neighbouring doubles (the ties), one step either side of them,
subnormals, values around the overflow limit, very long digit strings and
literals far below the smallest subnormal."""
import os, random, struct, subprocess, sys
from decimal import Decimal, getcontext
from fractions import Fraction

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "reference"))
from dwasm.check import check
from dwasm.codegen import compile_program
from dwasm.parser import parse

WASM = os.path.join(ROOT, "dist", "dwc.wasm")
getcontext().prec = 1200

def plain(d):
    s = format(d, "f")
    if "." not in s:
        s += ".0"
    return s

def midpoint(bits):
    x = struct.unpack("<d", struct.pack("<Q", bits))[0]
    y = struct.unpack("<d", struct.pack("<Q", bits + 1))[0]
    f = (Fraction(x) + Fraction(y)) / 2
    return Decimal(f.numerator) / Decimal(f.denominator)

def literals(rng, count):
    out = []
    for _ in range(count):
        kind = rng.randrange(8)
        if kind == 0:
            out.append("%d.%d" % (rng.randrange(10 ** rng.randint(1, 18)), rng.randrange(10 ** rng.randint(1, 18))))
        elif kind == 1:
            out.append("0." + "0" * rng.randint(0, 40) + str(rng.randrange(1, 10 ** rng.randint(1, 20))))
        elif kind == 2:
            bits = rng.randrange(1, 0x7FEF_FFFF_FFFF_FFFE)
            exact = midpoint(bits)
            out.append(plain(exact))
        elif kind == 3:
            bits = rng.randrange(1, 0x7FEF_FFFF_FFFF_FFFE)
            exact = midpoint(bits)
            delta = Decimal(1).scaleb(exact.adjusted() - rng.randint(20, 60))
            out.append(plain(exact + rng.choice([delta, -delta])))
        elif kind == 4:
            bits = rng.randrange(1, 1 << 52)
            exact = midpoint(bits)
            out.append(plain(exact))
        elif kind == 5:
            out.append(str(rng.randrange(1, 10 ** rng.randint(300, 330))) + ".5")
        elif kind == 6:
            out.append("0." + "".join(rng.choice("0123456789") for _ in range(rng.randint(300, 900))))
        else:
            digits = rng.randint(1, 17)
            out.append("%d.%0*d" % (rng.randrange(10 ** 5), digits, rng.randrange(10 ** digits)))
    fixed = ["0.0", "0.5", "1.0", "2.5", "4.0", "0.1", "0.2", "0.3", "123456789.123456789",
             "9007199254740993.0", "9007199254740992.5", "4503599627370497.5",
             "179769313486231570814527423731704356798070567525844996598917476803157260780028538760589558632766878171540458953514382464234321326889464182768467546703537516986049910576551282076245490090389328944075868508455133942304583236903222948165808559332123348274797826204144723168738177180919299881250404026184124858368.0",
             "179769313486231580793728971405303415079934132710037826936173778980444968292764750946649017977587207096330286416692887910946555547851940402630657488671505820681908902000708383676273854845817711531764475730270069855571366959622842914819860834936475292719074168444365510704342711559699508093042880177904174497791.0",
             "0.000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000001",
             "0." + "0" * 323 + "247032822920623272",
             "0." + "0" * 323 + "2470328229206232720882",
             "1" + "0" * 400 + ".0", "000123.4500", "0.0000"]
    return fixed + out

def main():
    seed = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    total = int(sys.argv[2]) if len(sys.argv) > 2 else 3000
    rng = random.Random(seed)
    lits = literals(rng, total)
    batch = 100
    bad = 0
    for i in range(0, len(lits), batch):
        chunk = lits[i:i + batch]
        text = "fn f(a: f64) {}\nfn main() {\n" + "".join("    f(%s);\n" % l for l in chunk) + "}\n"
        expected = compile_program(check(parse(text)))
        p = subprocess.run(["wasmtime", "run", WASM], input=text.encode(), capture_output=True)
        if p.returncode != 0 or p.stdout != expected:
            bad += 1
            for l in chunk:
                t = "fn f(a: f64) {}\nfn main() {\n    f(%s);\n}\n" % l
                e = compile_program(check(parse(t)))
                q = subprocess.run(["wasmtime", "run", WASM], input=t.encode(), capture_output=True)
                if q.stdout != e:
                    print("MISMATCH literal (%d chars): %s" % (len(l), l[:80]))
                    break
    print("float literals: %d checked in %d programs, %d programs differ" % (len(lits), (len(lits) + batch - 1) // batch, bad))
    return 1 if bad else 0

if __name__ == "__main__":
    sys.exit(main())
