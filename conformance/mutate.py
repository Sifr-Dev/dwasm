#!/usr/bin/env python3
"""Mutation check of the conformance suite. Each mutation breaks one thing in a copy of the
Python compiler; the suite should fail. A mutation that survives marks a gap in the suite."""
import os, shutil, subprocess, sys, tempfile
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
M = [
 ("codegen.py", '("i32", "/"): wasm.I32_DIV_S', '("i32", "/"): wasm.I32_REM_S'),
 ("codegen.py", '("i64", "%"): wasm.I64_REM_S', '("i64", "%"): wasm.I64_DIV_S'),
 ("codegen.py", '("i32", "<"): wasm.I32_LT_S', '("i32", "<"): wasm.I32_LE_S'),
 ("codegen.py", '("f64", ">="): wasm.F64_GE', '("f64", ">="): wasm.F64_GT'),
 ("codegen.py", '"load8": b"\\x2d\\x00\\x00"', '"load8": b"\\x2c\\x00\\x00"'),
 ("codegen.py", '"shru": b"\\x76"', '"shru": b"\\x75"'),
 ("codegen.py", '"memfill": b"\\xfc\\x0b\\x00"', '"memfill": b"\\xfc\\x0a\\x00\\x00"'),
 ("codegen.py", "self.emit(wasm.i32_const(1))\n                self.emit(wasm.ELSE)", "self.emit(wasm.i32_const(2))\n                self.emit(wasm.ELSE)"),
 ("codegen.py", "self.emit(wasm.I32_EQZ)\n            self.emit(wasm.br_if(1))", "self.emit(wasm.I32_EQZ)\n            self.emit(wasm.br_if(0))"),
 ("codegen.py", "wasm.I32_TRUNC_F64_S,", "b'\\xab',"),
 ("codegen.py", "wasm.I32_WRAP_I64,", "wasm.I64_EXTEND_I32_S,"),
 ("parser.py", '"t": 9', '"t": 8'),
 ("parser.py", 'address = 256 + len(self.strdata)', 'address = 257 + len(self.strdata)'),
 ("check.py", 'if fn.name in self.functions:', 'if False:'),
 ("check.py", 'self.fail(node, "! takes i32, found %s" % ty)', 'pass'),
 ("check.py", 'if ty == "i32" and not (-2 ** 31 <= node.value < 2 ** 31):', 'if False:'),
 ("wasm.py", 'I32_ADD = b"\\x6a"', 'I32_ADD = b"\\x6b"'),
 ("codegen.py", "wasm.i32_const(IOVEC_OFFSET + 4) + wasm.local_get(1) + wasm.i32_store(0)\n        out += wasm.i32_const(0)", "wasm.i32_const(IOVEC_OFFSET + 4) + wasm.local_get(1) + wasm.i32_store(0)\n        out += wasm.i32_const(2)"),
 # added after the 0.16 globals cases were written (the suite was not tuned on these before they were chosen, but they were chosen knowing the cases)
 ("codegen.py", "wasm.global_set(index[1]) if isinstance(index, tuple)", "wasm.global_get(index[1]) if isinstance(index, tuple)"),
 ("wasm.py", "entries.append(bytes([VALTYPE[valtype], 1]) + init)", "entries.append(bytes([VALTYPE[valtype], 0]) + init)"),
 ("wasm.py", 'init = (b"\\x41" if valtype == "i32" else b"\\x42")', 'init = (b"\\x42" if valtype == "i32" else b"\\x41")'),
 ("parser.py", 'if name.text in self.global_names:\n            raise ParseError("global is declared twice"', 'if False:\n            raise ParseError("global is declared twice"'),
 ("parser.py", "if v < lo or v > hi:", "if False:"),
 ("check.py", 'if name in self.globals:\n            return self.globals[name]', 'if False:\n            return self.globals[name]'),
 # added after the 0.17 array cases were written, same caveat as above
 # 0.37: the abounds helper's comparison and the folding-off branch are not reachable from a program
 # that compiles with folding on, so the two mutations that stood here were equivalent. These two
 # break the checks a program does reach: the helper call for a literal index outside the array, and
 # the inline check for a variable index.
 ("codegen.py", "        elif isinstance(idx, ast.IntLit):\n            self.emit(wasm.i32_const(size))\n            self.emit(wasm.call(self.module.abounds))", "        elif isinstance(idx, ast.IntLit):\n            self.emit(wasm.i32_const(size))\n            pass"),
 ("codegen.py", 'self.emit(b"\\x4f\\x04\\x40\\x00\\x0b")', 'self.emit(b"\\x4e\\x04\\x40\\x00\\x0b")'),
 ("codegen.py", "self.emit(wasm.i32_const(2 if ty == \"i32\" else 3))", "self.emit(wasm.i32_const(2))"),
 ("codegen.py", "self.emit(wasm.i32_const(base))", "self.emit(wasm.i32_const(base - 8))"),
 ("codegen.py", 'self.emit(b"\\x36\\x02\\x00" if ty == "i32" else b"\\x37\\x03\\x00")', 'self.emit(b"\\x36\\x02\\x00")'),
 ("check.py", "if area > program.pages * 65536:", "if False:"),
 ("parser.py", "if n < 1 or n > 16777216:", "if n < 1:"),
 ("parser.py", 'if name.text in self.array_names:\n            raise ParseError("array is declared twice"', 'if False:\n            raise ParseError("array is declared twice"'),
 # added after the 0.20 struct cases were written, same caveat as above
 ("parser.py", 'token.text + "." + field.text, IntLit(token.line, token.col, 0)', 'token.text + "." + field.text, IntLit(token.line, token.col, 1)'),
 ("parser.py", 'token.text + "." + field.text, IntLit', 'token.text + field.text, IntLit'),
 ("parser.py", 'self.array_names.add(name.text + "." + fname)\n            self.arrays.append((name.text + "." + fname,', 'self.array_names.add(name.text + "." + fname)\n            self.arrays.append((name.text + fname,'),
 ("parser.py", 'if any(f.text == g for g, _t in fields):', 'if False:'),
 ("parser.py", 'if name.text in self.structs:\n            raise ParseError("struct is declared twice"', 'if False:\n            raise ParseError("struct is declared twice"'),
 ("parser.py", 'if ty not in ("i32", "i64"):\n                raise ParseError("a field is i32 or i64"', 'if False:\n                raise ParseError("a field is i32 or i64"'),
 # a static of an unknown struct is refused twice (here and by the field lookup), so this edit alone
 # leaves it refused: no single-point mutant. conformance/reject/static_unknown_struct.dw checks it.
 ("parser.py", 'if name.text in self.statics:\n            raise ParseError("static is declared twice"', 'if False:\n            raise ParseError("static is declared twice"'),
 # added after the 0.18 import cases were written, same caveat as above
 ("codegen.py", 'module.add_import("env", fn.name, t)', 'module.add_import("host", fn.name, t)'),
 ("codegen.py", 'self.user[fn.name] = module.add_import("env", fn.name, t)', 'self.user[fn.name] = 1 + module.add_import("env", fn.name, t)'),
 ("codegen.py", 'module.add_type([p.type for p in fn.params], [fn.ret] if fn.ret else [])\n                self.user', 'm.add_type([p.type for p in fn.params], [])\n                self.user'),
 # the eight spaces matter: the same line appears unindented in deadfn_program (0.37), where the mutation
# would be equivalent, so the mutant has to name the one inside Generator.generate
 ("codegen.py", '        defined = [fn for fn in program.functions if not fn.imported]', '        defined = list(program.functions)'),
 ("parser.py", 'if imported:\n            self.expect(";")', 'if imported:\n            self.accept(";")'),
 ("check.py", 'if fn.imported:\n                names = set()', 'if False:\n                names = set()'),
 ("check.py", 'if fn.imported:\n                    self.fail(fn, "main cannot be imported")', 'if False:\n                    pass'),
 ("check.py", 'self.fail(node.index, "an array index must be i32")', 'pass'),
 # 0.33 dead code: the conformance suite cannot see these (dead code does not change what a
 # program prints), so each one names the gate that must catch it
 ("codegen.py", "if self.folding and terminates(stmt) and", "if False and terminates(stmt) and", "verify/dead.py"),
 ("codegen.py", "and node.cond.value == 0 \\", "and node.cond.value == 1 \\", "verify/dead.py"),
 ("codegen.py", "            if node.cond.value != 0:\n                self.block(node.then)", "            if node.cond.value == 0:\n                self.block(node.then)", "verify/dead.py"),
 ("codegen.py", "    if isinstance(stmt, ast.Let):\n        return True", "    if isinstance(stmt, ast.Let):\n        return False", "verify/dead.py"),
 # 0.34 hoisting, 0.35 inlining, 0.36 common subexpressions: the conformance suite sees the output
 # of these programs, not the shape of the code, so each one names the gate that must catch it
 ("codegen.py", "hoist = self.hoist_find(node.body) if self.folding else None", "hoist = None", "verify/hoist.py"),
 ("codegen.py", "return 0 if self.body_assigns(body.stmts, node.name) else 1", "return 1", "verify/hoist.py"),
 ("codegen.py", "if node.op in (\"/\", \"%\"):\n                return 0  # it can trap, and the loop may run zero times", "if False:\n                return 0", "verify/hoist.py"),
 ("codegen.py", "if any(inl_uses(expr, name) > 1 for name in params):\n            continue", "if False:\n            continue", "verify/inline.py"),
 ("codegen.py", "if not all(isinstance(a, (ast.IntLit, ast.BoolLit, ast.FloatLit, ast.Var)) for a in call.args):\n                return False", "if False:\n                return False", "verify/inline.py"),
 ("codegen.py", "if len(body) != 1 or not isinstance(body[0], ast.Return) or body[0].value is None:\n            continue", "if False:\n            continue", "verify/inline.py"),
 ("codegen.py", "and cse_nodes(node.left) >= 3 and cse_pure(node.left) and cse_eq(node.left, node.right):", "and cse_nodes(node.left) >= 3 and cse_pure(node.left) and True:", "verify/cse.py"),
 ("codegen.py", "if node.op in (\"/\", \"%\"):\n            return False", "if False:\n            return False", "verify/cse.py"),
 # an array read is refused twice on purpose: cse_pure answers no for it and cse_eq answers that two
 # array reads are not the same, so no single edit breaks the pair and there is no single-point mutant
 # for it. verify/cse.py's "an array read twice" case is what checks the pair by hand.
 ("codegen.py", "        return a.name == b.name", "        return True", "verify/cse.py"),
]
from concurrent.futures import ThreadPoolExecutor
def one(i):
    fn, a, b = M[i][:3]
    d = tempfile.mkdtemp()
    shutil.copytree(os.path.join(root, "reference"), d + "/reference")
    os.makedirs(d + "/tools"); shutil.copy(os.path.join(root, "tools/pydwc.py"), d + "/tools/")
    f = d + "/reference/dwasm/" + fn; src = open(f).read()
    if a not in src: return i, None
    open(f, "w").write(src.replace(a, b, 1))
    if len(M[i]) > 3:
        # a gate that runs in the tree, against the mutated copy of the reference
        env = dict(os.environ, DASM_PY=os.path.join(d, "tools/pydwc.py"))
        r = subprocess.run([sys.executable, os.path.join(root, M[i][3])], capture_output=True, text=True, env=env, cwd=root)
    else:
        r = subprocess.run([sys.executable, os.path.join(root, "conformance/run.py"), "python3 " + d + "/tools/pydwc.py"], capture_output=True, text=True, env=dict(os.environ, FAIL_FAST="1", RUN_TIMEOUT="2"))
    shutil.rmtree(d)
    return i, r.returncode != 0
# an optional range lets the run be split, because the conformance half takes about two minutes
lo = int(sys.argv[1]) if len(sys.argv) > 1 else 0
hi = int(sys.argv[2]) if len(sys.argv) > 2 else len(M)
killed = 0
with ThreadPoolExecutor(1) as ex:
    for i, k in ex.map(one, range(lo, hi)):
        fn, a, b = M[i][:3]
        if k is None: print("mutation %d: pattern not found" % i, flush=True); sys.exit(2)
        killed += k
        print("mutation %2d %-10s %-60s %s" % (i, fn, repr(a[:55]), "killed" if k else "SURVIVED"), flush=True)
print("killed %d of %d" % (killed, hi - lo))
sys.exit(0 if killed == hi - lo else 1)
