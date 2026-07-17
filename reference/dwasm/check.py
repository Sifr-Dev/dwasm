"""Type checker for the D working language.

The checker walks the AST once, resolves every name to a type, and annotates each
expression node with a `ty` attribute that the code generator reads. Errors carry
a source position.
"""

from . import ast
from .parser import MAX_FUNCTIONS, MAX_LOCALS, MAX_PARAMS

NUMERIC = ("i32", "i64", "f64")

# name -> (parameter types, result)
INTRINSICS = {
    "load8": (["i32"], "i32"), "load32": (["i32"], "i32"), "load64": (["i32"], "i64"),
    "store8": (["i32", "i32"], "void"), "store32": (["i32", "i32"], "void"),
    "store64": (["i32", "i64"], "void"), "trap": ([], "void"),
    "read_in": (["i32", "i32"], "i32"), "write_out": (["i32", "i32"], "void"),
    "band": (["i32", "i32"], "i32"), "bor": (["i32", "i32"], "i32"), "bxor": (["i32", "i32"], "i32"),
    "shl": (["i32", "i32"], "i32"), "shru": (["i32", "i32"], "i32"),
    "memcopy": (["i32", "i32", "i32"], "void"), "memfill": (["i32", "i32", "i32"], "void"),
    # 0.64: exit 1 through proc_exit, so a diagnostic ends the process cleanly instead of trapping
    "lexit": ([], "void"),
}
VOID = "void"


class CheckError(Exception):
    def __init__(self, message, line, col):
        super().__init__("%d:%d: %s" % (line, col, message))
        self.message = message
        self.line = line
        self.col = col


def array_base(strlen):
    """first address of the array area: after the string literals, aligned to 8"""
    return (256 + strlen + 7) // 8 * 8


class Checker:
    def __init__(self):
        self.functions = {}
        self.fn_ret2 = {}
        self.scopes = []
        self.globals = {}
        self.current = None
        self.uses_read = False

    def fail(self, node, message):
        raise CheckError(message, node.line, node.col)

    def check(self, program):
        seen_main = False
        self.globals = {g[0]: g[1] for g in program.globals}
        self.arrays = {a[0]: (a[1], a[2]) for a in program.arrays}
        area = array_base(len(program.strdata))
        for _n, aty, asize, aline, acol in program.arrays:
            area = (area + 7) // 8 * 8 + asize * (4 if aty == "i32" else (1 if aty in ("i8", "u8") else 8))
            if area > program.pages * 65536:
                raise CheckError("the arrays do not fit in memory (declare more pages)", aline, acol)
        for fn in program.functions:
            if fn.name in INTRINSICS:
                self.fail(fn, "this name is a built-in")
            if fn.name in self.functions:
                self.fail(fn, "function %r is declared twice" % fn.name)
            if fn.name == "main":
                if fn.imported:
                    self.fail(fn, "main cannot be imported")
                seen_main = True
                if fn.params:
                    self.fail(fn, "main takes no parameters")
                if fn.ret2 is not None or fn.ret not in (None, "i32"):
                    self.fail(fn, "main returns i32 or nothing")
            for param in fn.params:
                pass
            if len(self.functions) >= MAX_FUNCTIONS:
                raise CheckError("too many functions for this compiler", fn.name_line, fn.name_col)
            self.functions[fn.name] = ([p.type for p in fn.params], fn.ret)
            self.fn_ret2[fn.name] = fn.ret2
        if not seen_main:
            self.fail(program, "a program needs a main function")

        for fn in program.functions:
            if fn.imported:
                names = set()
                for param in fn.params:
                    if param.name in names:
                        self.fail(param, "parameter %r is declared twice" % param.name)
                    names.add(param.name)
                continue
            self.current = fn
            self.scopes = [{}]
            self.nlocals = 0
            names = set()
            for index, param in enumerate(fn.params):
                if index >= MAX_PARAMS:
                    raise CheckError("too many parameters in this function for this compiler",
                                     param.line, param.col)
                if index + 4 > MAX_LOCALS:
                    raise CheckError("too many locals in this function for this compiler",
                                     param.line, param.col)
                if param.name in names:
                    self.fail(param, "parameter %r is declared twice" % param.name)
                names.add(param.name)
                self.scopes[0][param.name] = param.type
            self.block(fn.body, new_scope=False)
            if fn.ret is not None and not self.always_returns(fn.body):
                self.fail(fn, "function %r can reach its end without returning a value" % fn.name)
        program.uses_read = self.uses_read
        return program

    def block(self, block, new_scope=True):
        if new_scope:
            self.scopes.append({})
        for stmt in block.stmts:
            self.stmt(stmt)
        if new_scope:
            self.scopes.pop()

    def lookup(self, node, name):
        for scope in reversed(self.scopes):
            if name in scope:
                return scope[name]
        if name in self.globals:
            return self.globals[name]
        self.fail(node, "unknown variable %r" % name)

    def declare(self, node, name, ty):
        if name in self.scopes[-1]:
            self.fail(node, "variable %r is declared twice in this scope" % name)
        self.scopes[-1][name] = ty

    def pair_let(self, node):
        """0.57: `let a, b = f()` where f returns two values."""
        if not isinstance(node.value, ast.Call):
            self.fail(node, "a let with two names needs a call on the right")
        name = node.value.name
        if self.fn_ret2.get(name) is None:
            self.fail(node, "this function returns one value")
        self.pair_ok = id(node.value)
        self.infer(node.value, None)
        self.pair_ok = None
        r1, r2 = self.functions[name][1], self.fn_ret2[name]
        slot = len(self.current.params) + 5 + self.nlocals
        if slot + 1 >= MAX_LOCALS:
            raise CheckError("too many locals in this function for this compiler",
                             node.name_line, node.name_col)
        self.nlocals += 2
        node.ty = r1
        node.ret2_ty = r2
        node.slot2 = slot + 1
        self.declare(node, node.name, r1)
        self.declare(node, node.name2, r2)

    def stmt(self, node):
        if isinstance(node, ast.Let) and node.name2 is not None:
            self.pair_let(node)
        elif isinstance(node, ast.Let):
            ty = self.infer(node.value, node.type)
            if ty == VOID:
                self.fail(node, "a let cannot bind a void expression")
            if node.type is not None and ty != node.type:
                self.fail(node, "declared %s but the value is %s" % (node.type, ty))
            node.ty = ty
            slot = len(self.current.params) + 5 + self.nlocals  # 0.34/0.40: five temporaries
            if slot >= MAX_LOCALS:
                raise CheckError("too many locals in this function for this compiler",
                                 node.name_line, node.name_col)
            self.nlocals += 1
            self.declare(node, node.name, ty)
        elif isinstance(node, ast.IndexAssign):
            if node.name not in self.arrays:
                self.fail(node, "unknown array %r" % node.name)
            elem = self.arrays[node.name][0]
            # an i8 or u8 element stores and reads as i32: i32.store8, i32.load8_s, i32.load8_u
            if elem in ("i8", "u8"):
                elem = "i32"
            if self.infer(node.index, "i32") != "i32":
                self.fail(node.index, "an array index must be i32")
            if self.infer(node.value, elem) != elem:
                self.fail(node, "cannot store a value of the wrong type in %r" % node.name)
        elif isinstance(node, ast.Assign):
            ty = self.lookup(node, node.name)
            value_ty = self.infer(node.value, ty)
            if value_ty != ty:
                self.fail(node, "cannot assign %s to %r of type %s" % (value_ty, node.name, ty))
        elif isinstance(node, ast.If):
            cond = self.infer(node.cond, "i32")
            if cond != "i32":
                self.fail(node.cond, "an if condition must be i32, found %s" % cond)
            self.block(node.then)
            if node.other is not None:
                if isinstance(node.other, ast.If):
                    self.stmt(node.other)
                else:
                    self.block(node.other)
        elif isinstance(node, ast.While):
            cond = self.infer(node.cond, "i32")
            if cond != "i32":
                self.fail(node.cond, "a while condition must be i32, found %s" % cond)
            self.block(node.body)
        elif isinstance(node, ast.Return) and node.value2 is not None:
            ret, ret2 = self.current.ret, self.current.ret2
            if ret2 is None:
                self.fail(node, "this function returns one value")
            ty = self.infer(node.value, ret)
            if ty != ret:
                self.fail(node, "returning %s from a function that returns %s" % (ty, ret))
            ty = self.infer(node.value2, ret2)
            if ty != ret2:
                self.fail(node, "returning %s from a function that returns %s" % (ty, ret2))
        elif isinstance(node, ast.Return):
            if self.current.ret2 is not None:
                self.fail(node, "this function returns two values")
            ret = self.current.ret
            if ret is None:
                if node.value is not None:
                    # 0.58: `return f();` where f returns nothing is a tail call
                    if isinstance(node.value, ast.Call) and node.value.name in self.functions \
                            and self.functions[node.value.name][1] is None \
                            and self.fn_ret2.get(node.value.name) is None:
                        self.infer(node.value, None)
                        node.tail = True
                        return
                    self.fail(node, "this function returns nothing")
            else:
                if node.value is None:
                    self.fail(node, "this function must return %s" % ret)
                ty = self.infer(node.value, ret)
                if ty != ret:
                    self.fail(node, "returning %s from a function that returns %s" % (ty, ret))
                # 0.58: `return f(...)` where f has this function's result types is a tail call
                if isinstance(node.value, ast.Call) and node.value.name in self.functions \
                        and self.functions[node.value.name][1] == ret \
                        and self.fn_ret2.get(node.value.name) == self.current.ret2:
                    node.tail = True
        elif isinstance(node, ast.Print):
            ty = self.infer(node.value, None)
            if ty not in ("i32", "i64"):
                self.fail(node.value, "print takes i32 or i64, found %s (cast it first)" % ty)
        elif isinstance(node, ast.ExprStmt):
            # 0.57: a two-result call on its own drops both results
            if isinstance(node.value, ast.Call) and self.fn_ret2.get(node.value.name) is not None:
                self.pair_ok = id(node.value)
                self.infer(node.value, None)
                self.pair_ok = None
                node.value.pair_drop = True
                node.value.ty = VOID
            else:
                self.infer(node.value, None)
        elif isinstance(node, ast.Block):
            self.block(node)
        else:
            self.fail(node, "unsupported statement")

    def infer(self, node, expected):
        if isinstance(node, ast.IntLit):
            ty = expected if expected in ("i32", "i64") else "i32"
            if ty == "i32" and not (-2 ** 31 <= node.value < 2 ** 31):
                self.fail(node, "literal %d does not fit in i32" % node.value)
            if ty == "i64" and not (-2 ** 63 <= node.value < 2 ** 63):
                self.fail(node, "literal %d does not fit in i64" % node.value)
            node.ty = ty
            return ty
        if isinstance(node, ast.FloatLit):
            if expected in ("i32", "i64"):
                self.fail(node, "a float literal is f64, not %s" % expected)
            node.ty = "f64"
            return "f64"
        if isinstance(node, ast.BoolLit):
            node.ty = "i32"
            return "i32"
        if isinstance(node, ast.Var):
            node.ty = self.lookup(node, node.name)
            return node.ty
        if isinstance(node, ast.Index):
            if node.name not in self.arrays:
                self.fail(node, "unknown array %r" % node.name)
            if self.infer(node.index, "i32") != "i32":
                self.fail(node.index, "an array index must be i32")
            node.ty = self.arrays[node.name][0]
            if node.ty in ("i8", "u8"):
                node.ty = "i32"
            return node.ty
        if isinstance(node, ast.Cast):
            src = self.infer(node.value, None)
            if src not in NUMERIC:
                self.fail(node, "cannot cast %s" % src)
            node.ty = node.type
            return node.type
        if isinstance(node, ast.Unary):
            if node.op == "!":
                ty = self.infer(node.value, "i32")
                if ty != "i32":
                    self.fail(node, "! takes i32, found %s" % ty)
                node.ty = "i32"
                return "i32"
            hint = expected if expected in ("i32", "i64", "f64") else None
            if isinstance(node.value, ast.IntLit) and hint is None and abs(node.value.value) > 2 ** 31 - 1:
                hint = "i64"
            ty = self.infer(node.value, hint)
            if ty not in NUMERIC:
                self.fail(node, "cannot negate %s" % ty)
            node.ty = ty
            return ty
        if isinstance(node, ast.Binary):
            if node.op in ("&&", "||"):
                lt = self.infer(node.left, "i32")
                rt = self.infer(node.right, "i32")
                if lt != "i32" or rt != "i32":
                    self.fail(node, "%s takes i32 operands" % node.op)
                node.ty = "i32"
                return "i32"
            if node.op in ("==", "!=", "<", "<=", ">", ">="):
                lt = self.infer(node.left, None)
                rt = self.infer(node.right, lt)
                if lt != rt:
                    self.fail(node, "cannot compare %s with %s" % (lt, rt))
                if lt not in NUMERIC:
                    self.fail(node, "cannot compare %s" % lt)
                node.ty = "i32"
                return "i32"
            hint = expected if expected in ("i32", "i64", "f64") else None
            if isinstance(node.left, ast.IntLit):
                rt = self.infer(node.right, hint)
                lt = self.infer(node.left, rt)
            else:
                lt = self.infer(node.left, hint)
                rt = self.infer(node.right, lt)
            if lt != rt:
                self.fail(node, "%s needs operands of one type, found %s and %s" % (node.op, lt, rt))
            if lt not in NUMERIC or (lt == "f64" and node.op == "%"):
                self.fail(node, "cannot apply %s to %s" % (node.op, lt))
            node.ty = lt
            return lt
        if isinstance(node, ast.Call) and node.name in INTRINSICS:
            params, ret = INTRINSICS[node.name]
            if len(params) != len(node.args):
                self.fail(node, "wrong number of arguments")
            for arg, want in zip(node.args, params):
                got = self.infer(arg, want)
                if got != want:
                    self.fail(arg, "%s expects %s, found %s" % (node.name, want, got))
            if node.name == "read_in":
                self.uses_read = True
            node.ty = ret
            return ret
        if isinstance(node, ast.Call):
            if node.name not in self.functions:
                self.fail(node, "unknown function %r" % node.name)
            if self.fn_ret2.get(node.name) is not None and getattr(self, "pair_ok", None) != id(node):
                self.fail(node, "a function that returns two values can only be called in a let with two names, or on its own as a statement")
            params, ret = self.functions[node.name]
            if len(params) != len(node.args):
                self.fail(node, "%s takes %d arguments, %d given" % (node.name, len(params), len(node.args)))
            for arg, want in zip(node.args, params):
                got = self.infer(arg, want)
                if got != want:
                    self.fail(arg, "%s expects %s, found %s" % (node.name, want, got))
            if self.fn_ret2.get(node.name) is not None:
                node.ty = VOID
                return VOID
            node.ty = ret if ret is not None else VOID
            return node.ty
        self.fail(node, "unsupported expression")

    def always_returns(self, block):
        for stmt in block.stmts:
            if isinstance(stmt, ast.Return):
                return True
            if isinstance(stmt, ast.If):
                if stmt.other is None:
                    continue
                other_ok = (
                    self.always_returns(stmt.other)
                    if isinstance(stmt.other, ast.Block)
                    else self.always_returns(ast.Block(stmt.other.line, stmt.other.col, [stmt.other]))
                )
                if self.always_returns(stmt.then) and other_ok:
                    return True
        return False


def check(program):
    return Checker().check(program)
