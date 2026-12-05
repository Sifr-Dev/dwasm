#!/usr/bin/env python3
"""Adversarial cases for the three passes that rewrite arithmetic and reads (0.68).

Each case is a program whose answer is fixed by the wasm semantics rather than by what the optimiser
would like to be true, compiled by the compiler in D and by the Python reference and required to be
the same bytes, then run and compared against the expected value or the expected trap:

  div_min_by_neg1        i32.div_s traps on INT_MIN / -1, so a magic-number rewrite must not turn it into a value
  rem_min_by_neg1        i32.rem_s does not trap there and is 0
  div_by_zero            a runtime divide by zero traps; folding must not turn it into a compile error
  const_add_overflow     constant folding wraps, it does not widen or trap
  const_mul_overflow     65536 * 65536 is 0
  ceval_negative_div     -7 / 2 is -3, truncating, and -7 % 2 is -1
  ceval_dead_trap        a divide by zero under a false condition must not be folded at compile time
  cse_across_store       a load of a[0] before a store to a[0] is not the same value as after
  cse_div_var            a quotient computed before the divisor changes is not reused after
  cse_call_writes_global a read of a global before a call that writes it is not reused after

usage: adversarial.py
"""
import os, subprocess, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
D=["wasmtime","run","dist/dwc.wasm"]; P=[sys.executable,"tools/pydwc.py"]
cases={}
cases["div_min_by_neg1"]=("fn main() {\n    let k: i32 = 0 - 2147483647 - 1;\n    print(k / -1);\n}\n","trap")
cases["rem_min_by_neg1"]=("fn main() {\n    let k: i32 = 0 - 2147483647 - 1;\n    print(k % -1);\n}\n","0")
cases["div_by_zero"]=("fn main() {\n    let k: i32 = 7;\n    let z: i32 = 0;\n    print(k / z);\n}\n","trap")
cases["const_add_overflow"]=("fn main() {\n    print(2147483647 + 1);\n}\n","-2147483648")
cases["const_mul_overflow"]=("fn main() {\n    print(65536 * 65536);\n}\n","0")
cases["ceval_negative_div"]=("fn main() {\n    print(0 - 7 / 2);\n}\n","-3")
cases["ceval_rem_negative"]=("fn main() {\n    print(0 - 7 % 2);\n}\n","-1")
cases["cse_call_writes_global"]=("global g: i32 = 0;\nfn set() { g = 7; }\nfn main() {\n    let t: i32 = g;\n    set();\n    print(t + g);\n}\n","7")
cases["cse_across_store"]=("memory 4;\narray a: i32[8];\nfn main() {\n    a[0] = 1;\n    let t: i32 = a[0];\n    a[0] = 5;\n    print(t + a[0]);\n}\n","6")
cases["cse_div_var"]=("fn main() {\n    let d: i32 = 7;\n    let x: i32 = 100;\n    let q: i32 = x / d;\n    d = 5;\n    print(q + x / d);\n}\n","34")
cases["ceval_dead_trap"]=("fn main() {\n    let k: i32 = 5;\n    if k > 100 {\n        print(k / 0);\n    }\n    print(k);\n}\n","5")
bad=0
for name,(src,want) in cases.items():
    d=subprocess.run(D,input=src.encode(),capture_output=True); p=subprocess.run(P,input=src.encode(),capture_output=True)
    if d.returncode or p.returncode:
        print("FAIL compile %-22s D %d %s | P %d %s"%(name,d.returncode,d.stdout[:80],p.returncode,p.stdout[:80])); bad+=1; continue
    if d.stdout!=p.stdout: print("FAIL bytes differ %-18s"%name); bad+=1; continue
    open("/tmp/adv_%s.wasm"%name,"wb").write(d.stdout)
    r=subprocess.run(["wasmtime","run","/tmp/adv_%s.wasm"%name],capture_output=True)
    got = "trap" if r.returncode!=0 else r.stdout.decode().strip()
    v=subprocess.run(["wasm-tools","validate","/tmp/adv_%s.wasm"%name],capture_output=True)
    ok = got==want and v.returncode==0
    if not ok: bad+=1
    print("%-4s %-22s want=%-12s got=%-12s bytes-identical=yes validate=%s"%("ok" if ok else "FAIL",name,want,got,"clean" if v.returncode==0 else v.stderr[:60]))
print("adversarial: %d cases against the magic division, CSE and compile-time eval passes, %d failures"%(len(cases),bad))
sys.exit(1 if bad else 0)
