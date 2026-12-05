"""WebAssembly code generation for the D working language.

The module imports one function from WASI, `fd_write`, so a compiled program is a
real WASI command: running it under a runtime prints to standard output. Printing
is implemented in generated WebAssembly, including the integer to decimal
conversion, so the module carries no formatting code from the host.
"""

import os
import copy
import dataclasses

from . import ast
from . import wasm
from .check import array_base
from .interp import BITOPS, Frame, Interpreter, Trap

NEWLINE_OFFSET = 0
DIGIT_BASE = 32
DIGIT_END = 64
IOVEC_OFFSET = 72
NWRITTEN_OFFSET = 80

# 0.68.1: a leading minus on a literal is a Unary node, not a literal. The SIMD matchers look for a
# literal constant, so these two helpers see through exactly one unary minus. A double negation stays a
# unary node. They mirror lit_int / fold_neg_float in compiler/src/05_emit.dw.
def int_lit_value(node):
    if isinstance(node, ast.IntLit):
        return node.value
    if isinstance(node, ast.Unary) and node.op == "-" and isinstance(node.value, ast.IntLit):
        return -node.value.value
    return None


def float_lit(node):
    if isinstance(node, ast.FloatLit):
        return node
    if isinstance(node, ast.Unary) and node.op == "-" and isinstance(node.value, ast.FloatLit):
        return ast.FloatLit(node.line, node.col, -node.value.value)
    return None

# 0.68.1: named element sizes, the single definition used by the array and SIMD paths. Mirrors
# elem_bytes in compiler/src/05_emit.dw.
ELEM_BYTES = {"i8": 1, "u8": 1, "i32": 4, "i64": 8, "f64": 8}


def elem_bytes(ty):
    return ELEM_BYTES[ty]


MEMORY_PAGES = 1

BINOP = {
    ("i32", "+"): wasm.I32_ADD,
    ("i32", "-"): wasm.I32_SUB,
    ("i32", "*"): wasm.I32_MUL,
    ("i32", "/"): wasm.I32_DIV_S,
    ("i32", "%"): wasm.I32_REM_S,
    ("i64", "+"): wasm.I64_ADD,
    ("i64", "-"): wasm.I64_SUB,
    ("i64", "*"): wasm.I64_MUL,
    ("i64", "/"): wasm.I64_DIV_S,
    ("i64", "%"): wasm.I64_REM_S,
    ("f64", "+"): wasm.F64_ADD,
    ("f64", "-"): wasm.F64_SUB,
    ("f64", "*"): wasm.F64_MUL,
    ("f64", "/"): wasm.F64_DIV,
    ("i32", "=="): wasm.I32_EQ,
    ("i32", "!="): wasm.I32_NE,
    ("i32", "<"): wasm.I32_LT_S,
    ("i32", ">"): wasm.I32_GT_S,
    ("i32", "<="): wasm.I32_LE_S,
    ("i32", ">="): wasm.I32_GE_S,
    ("i64", "=="): wasm.I64_EQ,
    ("i64", "!="): wasm.I64_NE,
    ("i64", "<"): wasm.I64_LT_S,
    ("i64", ">"): wasm.I64_GT_S,
    ("i64", "<="): wasm.I64_LE_S,
    ("i64", ">="): wasm.I64_GE_S,
    ("f64", "=="): wasm.F64_EQ,
    ("f64", "!="): wasm.F64_NE,
    ("f64", "<"): wasm.F64_LT,
    ("f64", ">"): wasm.F64_GT,
    ("f64", "<="): wasm.F64_LE,
    ("f64", ">="): wasm.F64_GE,
}

CONVERT = {
    ("i32", "i64"): wasm.I64_EXTEND_I32_S,
    ("i32", "f64"): wasm.F64_CONVERT_I32_S,
    ("i64", "i32"): wasm.I32_WRAP_I64,
    ("i64", "f64"): wasm.F64_CONVERT_I64_S,
    ("f64", "i32"): wasm.I32_TRUNC_F64_S,
    ("f64", "i64"): wasm.I64_TRUNC_F64_S,
}


INTRINSIC_BYTES = {
    "load8": b"\x2d\x00\x00", "load32": b"\x28\x02\x00", "load64": b"\x29\x03\x00",
    "store8": b"\x3a\x00\x00", "store32": b"\x36\x02\x00", "store64": b"\x37\x03\x00",
    "trap": b"\x00", "band": b"\x71", "bor": b"\x72", "bxor": b"\x73", "shl": b"\x74",
    "shru": b"\x76", "memcopy": b"\xfc\x0a\x00\x00", "memfill": b"\xfc\x0b\x00",
}


def program_needs_bounds(program, amap):
    """True when the module needs the abounds helper: some array access has a literal index
    outside 0..size-1, the only case that still calls it (0.27). A literal index inside the
    array needs no check, a variable index is checked inline, and any other expression is
    checked inline through the temporary local.

    An explicit stack, not recursion: a 100,000 deep expression made the recursive version
    quadratic (each yield from re-walks the generator chain), which the depth check caught."""
    stack = [program]
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.Index, ast.IndexAssign)) and isinstance(node.index, ast.IntLit):
            size = amap[node.name][1] if node.name in amap else 0
            if not 0 <= node.index.value < size:
                return True
        for f in dataclasses.fields(node):
            v = getattr(node, f.name)
            if isinstance(v, ast.Node):
                stack.append(v)
            elif isinstance(v, list):
                for x in v:
                    if isinstance(x, ast.Node):
                        stack.append(x)
    return False


# --- dead code (0.33): the same rules as stmt_terminates and list_has_let in 05_emit.dw

def terminates(stmt):
    """True when the statement always transfers control: a return, or a call to trap."""
    if isinstance(stmt, ast.Return):
        return True
    if isinstance(stmt, ast.ExprStmt) and isinstance(stmt.value, ast.Call):
        return stmt.value.name == "trap"
    return False


def has_let(stmt):
    """True when the statement declares a local anywhere inside it."""
    if isinstance(stmt, ast.Let):
        return True
    if isinstance(stmt, ast.Block):
        return any(has_let(s) for s in stmt.stmts)
    if isinstance(stmt, ast.If):
        return any(has_let(s) for s in stmt.then.stmts) or (stmt.other is not None and has_let(stmt.other))
    if isinstance(stmt, ast.While):
        return any(has_let(s) for s in stmt.body.stmts)
    return False


def iv_count_lets(stmts):
    """0.44: how many locals the body declares, which is where the pointer locals start.
    Mirrors count_lets in the D emitter."""
    n = 0
    for st in stmts:
        if isinstance(st, ast.Let):
            n += 1
        if isinstance(st, ast.Block):
            n += iv_count_lets(st.stmts)
        elif isinstance(st, ast.If):
            n += iv_count_lets(st.then.stmts)
            o = st.other
            if o is not None:
                n += iv_count_lets(o.stmts if isinstance(o, ast.Block) else [o])
        elif isinstance(st, ast.While):
            n += iv_count_lets(st.body.stmts)
    return n


def _mark_expr(node, name, bound, amap):
    """mark every array access at `name` whose array the loop's bound covers"""
    stack = [node]
    while stack:
        n = stack.pop()
        if n is None:
            continue
        if isinstance(n, (list, tuple)):
            # a call's arguments arrive as a list, and a list has no __dict__, so without this the
            # walk stopped at every call: `print(f(v[i]))` kept a bounds check this compiler drops
            stack.extend(n)
            continue
        if isinstance(n, ast.Index):
            ty, size, base = amap[n.name]
            if isinstance(n.index, ast.Var) and n.index.name == name and size <= bound:
                n.index.proved = True
        fields = getattr(n, "__dict__", None)
        if fields:
            for v in fields.values():
                if isinstance(v, (ast.Node, list, tuple)):
                    stack.append(v)


def _mark_index(st, name, bound, amap):
    """mark a store's own index: _mark_expr only marks from an Index outward, and a store keeps its
    index bare"""
    idx = st.index
    ty, size, base = amap[st.name]
    if isinstance(idx, ast.Var) and idx.name == name and size <= bound:
        idx.proved = True


def _walk_proved(stmts, name, bound, amap):
    """walk a statement list in order, marking accesses while the loop's index is still the one the
    condition tested, and return True as soon as this list assigns it"""
    for st in stmts:
        if isinstance(st, ast.Assign):
            _mark_expr(st.value, name, bound, amap)
            if st.name == name:
                return True
        elif isinstance(st, ast.Let):
            _mark_expr(st.value, name, bound, amap)
        elif isinstance(st, (ast.Print, ast.ExprStmt)):
            _mark_expr(st.value, name, bound, amap)
        elif isinstance(st, ast.Return):
            if st.value is not None:
                _mark_expr(st.value, name, bound, amap)
        elif isinstance(st, ast.IndexAssign):
            _mark_index(st, name, bound, amap)
            _mark_expr(st.value, name, bound, amap)
        elif isinstance(st, ast.Block):
            if _walk_proved(st.stmts, name, bound, amap):
                return True
        elif isinstance(st, ast.If):
            _mark_expr(st.cond, name, bound, amap)
            if _walk_proved(st.then.stmts, name, bound, amap):
                return True
            if isinstance(st.other, ast.Block):
                if _walk_proved(st.other.stmts, name, bound, amap):
                    return True
            elif isinstance(st.other, ast.If):
                if _walk_proved([st.other], name, bound, amap):
                    return True
        elif isinstance(st, ast.While):
            _mark_expr(st.cond, name, bound, amap)
            if _walk_proved(st.body.stmts, name, bound, amap):
                return True
    return False


def fn_results(fn):
    """0.57: the result types of a function, one or two."""
    out = [fn.ret] if fn.ret else []
    if getattr(fn, "ret2", None):
        out.append(fn.ret2)
    return out


def magic_div(dm):
    """The magic number and the shift for dividing by dm, Hacker's Delight's magic.c (magic) for a positive
    divisor, worked in i64 so a doubling cannot overflow. Every value there is non-negative, so the signed
    divide is the unsigned one. As magic_num in compiler/src/05_emit.dw."""
    t = 2147483648
    anc = t - 1 - t % dm
    p = 31
    q1 = t // anc
    r1 = t - q1 * anc
    q2 = t // dm
    r2 = t - q2 * dm
    while True:
        p += 1
        q1 *= 2
        r1 *= 2
        if r1 >= anc:
            q1 += 1
            r1 -= anc
        q2 *= 2
        r2 *= 2
        if r2 >= dm:
            q2 += 1
            r2 -= dm
        delta = dm - r2
        if not (q1 < delta or (q1 == delta and r1 == 0)):
            break
    m = q2 + 1
    if m >= t:
        m -= 2 * t
    return m, p - 32


class FunctionEmitter:
    def __init__(self, module, fn, index, folding=True):
        self.module = module
        self.fn = fn
        self.index = index
        # folding=False compiles without the optimisations (constant folding, strength reduction,
        # inline bounds checks, the temporary local). It exists for one purpose: the 0.5.0 seed
        # predates all of them, so tools/ddc.py compiles the 0.5.0 source this way and gets the
        # Rust-built seed byte for byte. It is a parameter and not a module flag (0.32) so a compile
        # cannot inherit the mode from whatever ran before it in the same process.
        self.folding = folding
        self.out = bytearray()
        # types of non-parameter locals, in index order: the two temporaries (i32 for array indexes,
        # i64 for a 64 bit dividend, 0.29), the loop-invariant temporary (0.34), then the user's lets
        self.locals = ["i32", "i64", "i32", "i32", "i32"] if folding else []
        # 0.34/0.40: the expressions the loop body being emitted reads from the three hoist temporaries,
        # and the index of the one being written right now (which is emitted, not read back)
        self.hoists = []
        self.hcur = -1
        self.scopes = [{}]
        self.param_count = len(fn.params)
        # 0.60: the quotient a statement keeps for a second division or remainder of the same name:
        # 0 nothing kept, 1 the quotient is in the i32 temporary local. Only a local name is kept,
        # because a call cannot change a local, and every other writer of that local drops the entry.
        self.dv = (0, 0, 0)

    def emit(self, data):
        self.out += data

    def tee(self, tmp, keep=False):
        """local.tee to a temporary. A tee writes the local the quotient entry points at, so it drops
        the entry unless this is the store that keeps it."""
        self.emit(b"\x22" + wasm.uleb(tmp))
        if not keep:
            self.dv = (0, 0, 0)

    def allocate(self, name, ty):
        index = self.param_count + len(self.locals)
        self.locals.append(ty)
        self.scopes[-1][name] = (ty, index)
        return index

    def prove(self, node):
        """0.38: mark array accesses whose index this loop's condition has already bounded.
        `while i < N { ... a[i] ... }` with N a literal, no let anywhere in the body (so no shadowing),
        the body not assigning i, and the array's size at most N."""
        cond = node.cond
        if not isinstance(cond, ast.Binary) or cond.op != "<":
            return
        if not isinstance(cond.left, ast.Var) or not isinstance(cond.right, ast.IntLit):
            return
        bound = cond.right.value
        if bound < 0 or bound > 2147483647:
            return
        if any(has_let(st) for st in node.body.stmts):
            return
        name = cond.left.name
        ty, slot = self.resolve(name)
        if not isinstance(slot, int):
            return
        _walk_proved(node.body.stmts, name, bound, self.module.amap)

    def array_address(self, node):
        """leaves the address of the element on the stack: the index, checked against the size
        by the abounds helper (a trap when it is outside 0..size-1 as an unsigned number)"""
        ty, size, base = self.module.amap[node.name]
        # 0.44: an access the loop walks with a pointer reads the pointer. The check moves to the
        # pointer: the distance from the base of the array, unsigned, must be inside the array.
        slot = getattr(node.index, "_iv_slot", 0) if self.folding else 0
        if slot:
            # 0.38 already proved this index inside the array, so the pointer is inside it too
            if not (isinstance(node.index, ast.Var) and getattr(node.index, "proved", False)) \
                    and not getattr(node.index, "_iv_proved", False):
                esize = 4 if ty == "i32" else (1 if ty in ("i8", "u8") else 8)
                self.emit(wasm.local_get(slot))
                self.emit(wasm.i32_const(base))
                self.emit(b"\x6b")                 # i32.sub
                self.emit(wasm.i32_const(size * esize))
                self.emit(b"\x4f")                 # i32.lt_u
                self.emit(b"\x04\x40\x00\x0b")   # if (void) unreachable end
            self.emit(wasm.local_get(slot))
            return ty
        self.expr(node.index)
        idx = node.index
        if not self.folding:
            self.emit(wasm.i32_const(size))
            self.emit(wasm.call(self.module.abounds))
        elif isinstance(idx, ast.IntLit) and 0 <= idx.value < size:
            pass  # a literal index inside the array needs no check
        elif isinstance(idx, ast.Var):
            # the index is already on the stack; this pushes a second copy for the check, which is why
            # the whole sequence is skipped when 0.38 proved the index is in range
            if not getattr(idx, "proved", False) and not getattr(idx, "_rg_proved", False):
                self.expr(idx)
                self.emit(wasm.i32_const(size))
                self.emit(b"\x4f\x04\x40\x00\x0b")
        elif isinstance(idx, ast.IntLit):
            self.emit(wasm.i32_const(size))
            self.emit(wasm.call(self.module.abounds))
        elif not getattr(idx, "_rg_proved", False):
            self.tee(self.param_count)
            self.emit(wasm.i32_const(size))
            self.emit(b"\x4f\x04\x40\x00\x0b")
            self.emit(wasm.local_get(self.param_count))
        self.emit(wasm.i32_const(2 if ty == "i32" else (0 if ty in ("i8", "u8") else 3)))
        self.emit(b"\x74")
        self.emit(wasm.i32_const(base))
        self.emit(wasm.I32_ADD)
        return ty

    def resolve(self, name):
        for scope in reversed(self.scopes):
            if name in scope:
                return scope[name]
        return (self.module.gmap[name][0], ("g", self.module.gmap[name][1]))

    # ---- 0.44: induction-variable strength reduction ----
    # A loop whose body ends with `x = x + k` (k a positive literal) and never assigns x anywhere
    # else walks each array access a[x*c + j] with a pointer local: one add per iteration instead
    # of a multiply, and the bounds check moves to the pointer (the distance from the base of the
    # array, unsigned, must be inside the array, so an index the program made out of range still
    # traps where it did before). The D emitter implements the same pass; both must agree byte for
    # byte, so this mirrors iv_affine/iv_take/iv_mark/iv_plan there.

    # ---- 0.46: the range of a value inside a loop ----
    # A loop's condition bounds its counter: `while i < B` means i is at most B - 1 inside the body,
    # and `while n > 1` means n is at least 2. With the value the counter was given immediately
    # before the loop that is an interval, and an interval on the index of an array access is enough
    # to know the access is inside the array without checking it every iteration.

    def rng_clamp(self, lo, hi):
        if lo < -2147483648 or hi > 2147483647:
            return None
        return (lo, hi)

    def rng_expr(self, node):
        """(lo, hi) of an expression from the loop bounds on the stack, or None"""
        if node is None:
            return None
        if isinstance(node, ast.IntLit):
            return self.rng_clamp(node.value, node.value)
        if isinstance(node, ast.Var):
            for name, lo, hi in reversed(self.ivstack):
                if name == node.name:
                    return (lo, hi)
            return None
        if isinstance(node, ast.Unary):
            # only a negation has a range here; `!x` is 0 or 1 but this does not model it
            if node.op != "-":
                return None
            r = self.rng_expr(node.value)
            if r is None:
                return None
            return self.rng_clamp(-r[1], -r[0])
        if isinstance(node, ast.Binary):
            a = self.rng_expr(node.left)
            if a is None:
                return None
            b = self.rng_expr(node.right)
            if b is None:
                return None
            if node.op == "+":
                return self.rng_clamp(a[0] + b[0], a[1] + b[1])
            if node.op == "-":
                return self.rng_clamp(a[0] - b[1], a[1] - b[0])
            if node.op == "*":
                ps = [a[0] * b[0], a[0] * b[1], a[1] * b[0], a[1] * b[1]]
                return self.rng_clamp(min(ps), max(ps))
            return None
        return None

    def lit_pure(self, node, d=0):
        """True when an expression is worth remembering as the start of a range: literals, names
        and the operators that cannot trap or read memory"""
        if node is None or d > 16:
            return False
        if isinstance(node, (ast.IntLit, ast.Var)):
            return True
        if isinstance(node, ast.Unary):
            return self.lit_pure(node.value, d + 1)
        if isinstance(node, ast.Binary):
            if node.op in ("+", "-", "*"):
                return self.lit_pure(node.left, d + 1) and self.lit_pure(node.right, d + 1)
        return False

    def lit_exprs_clear(self):
        """an assignment changes the names an expression reads, so every expression entry goes; the
        literal entries are about one name each and stay"""
        for name in [n for n, v in self.lits.items() if not isinstance(v, ast.IntLit)]:
            del self.lits[name]

    def lit_note(self, name, value):
        """record what a let or an assignment leaves in a name: a literal, a pure expression, or
        nothing known"""
        self.lit_exprs_clear()
        if isinstance(value, ast.IntLit):
            self.lits[name] = value
            return
        if self.lit_pure(value):
            self.lits[name] = value
            return
        self.lits.pop(name, None)

    def iv_push_range(self, loop):
        """the interval the loop's condition gives its counter inside the body, tightened by the
        literal the counter was given immediately before the loop. Always pushes."""
        cond = loop.cond
        lo, hi = -2147483648, 2147483647
        name = None
        if isinstance(cond, ast.Binary) and isinstance(cond.left, ast.Var) \
                and isinstance(cond.right, ast.IntLit):
            if cond.op == "<":
                hi = cond.right.value - 1
            elif cond.op == "<=":
                hi = cond.right.value
            elif cond.op == ">":
                lo = cond.right.value + 1
            elif cond.op == ">=":
                lo = cond.right.value
            else:
                self.ivstack.append((None, lo, hi))
                return
            name = cond.left.name
        # 0.49: `v * v < B` bounds v from both sides without inverting anything, because the square
        # is monotone in |v|
        if name is None and isinstance(cond, ast.Binary) and cond.op in ("<", "<=") \
                and isinstance(cond.left, ast.Binary) and cond.left.op == "*" \
                and isinstance(cond.right, ast.IntLit):
            va, vb = cond.left.left, cond.left.right
            if isinstance(va, ast.Var) and isinstance(vb, ast.Var) and va.name == vb.name:
                bound = cond.right.value - (1 if cond.op == "<" else 0)
                if 0 <= bound <= 2147483647:
                    r = 0
                    while (r + 1) * (r + 1) <= bound:
                        r += 1
                    name = va.name
                    lo, hi = -r, r
        if name is not None and name in self.lits:
            entry = self.lits[name]
            if isinstance(entry, ast.IntLit):
                if entry.value > lo:
                    lo = entry.value
            else:
                # an expression the name was given: its range at the loop's entry, from the loops
                # around this one
                rr = self.rng_expr(entry)
                if rr is not None and rr[0] > lo:
                    lo = rr[0]
        self.ivstack.append((name, max(lo, -2147483648), min(hi, 2147483647)))
        # the body may assign anything, so nothing it leaves is a known literal outside
        self.lits.clear()

    def iv_range(self, c, terms, size):
        """True when every value c * x + the terms takes while the loop runs is inside the array"""
        if not self.ivstack:
            return False
        name, xlo, xhi = self.ivstack[-1]
        if name is None:
            return False
        lo = xlo * c
        hi = xhi * c
        for t in terms:
            r = self.rng_expr(t)
            if r is None:
                return False
            lo += r[0]
            hi += r[1]
        if lo < 0 or hi >= size:
            return False
        return self.rng_clamp(lo, hi) is not None

    def iv_assigns(self, stmts, name, stop):
        for st in stmts:
            if st is stop:
                return False
            if isinstance(st, (ast.Let, ast.Assign)) and st.name == name:
                return True
            if isinstance(st, ast.Block):
                if self.iv_assigns(st.stmts, name, stop):
                    return True
            elif isinstance(st, ast.If):
                if self.iv_assigns(st.then.stmts, name, stop):
                    return True
                o = st.other
                if o is not None and self.iv_assigns(o.stmts if isinstance(o, ast.Block) else [o], name, stop):
                    return True
            elif isinstance(st, ast.While):
                if self.iv_assigns(st.body.stmts, name, stop):
                    return True
        return False

    def iv_declares(self, stmts, name):
        """a let in the body that shadows the counter: this pass compares names, so it bails"""
        for st in stmts:
            if isinstance(st, ast.Let) and st.name == name:
                return True
            if isinstance(st, ast.Block):
                if self.iv_declares(st.stmts, name):
                    return True
            elif isinstance(st, ast.If):
                if self.iv_declares(st.then.stmts, name):
                    return True
                o = st.other
                if o is not None and self.iv_declares(o.stmts if isinstance(o, ast.Block) else [o], name):
                    return True
            elif isinstance(st, ast.While):
                if self.iv_declares(st.body.stmts, name):
                    return True
        return False

    def iv_term_ok(self, node, xname):
        """a term of an index is safe to compute once before the loop when it does not read the
        counter, does not read a variable the body assigns, and reads no array and calls nothing"""
        if node is None:
            return False
        if isinstance(node, ast.IntLit):
            return True
        if isinstance(node, ast.Var):
            if node.name == xname:
                return False
            return not self.iv_assigns(self.ivbody, node.name, self.ivlast)
        if isinstance(node, (ast.Unary, ast.Cast)):
            return self.iv_term_ok(node.value, xname)
        if isinstance(node, ast.Binary):
            return self.iv_term_ok(node.left, xname) and self.iv_term_ok(node.right, xname)
        return False

    def iv_affine(self, node, xname, terms):
        """("x", c) when the expression is c * x plus terms, ("term",) when it is a term of its own,
        None when it is neither; the terms are appended to `terms`"""
        if isinstance(node, ast.Var) and node.name == xname:
            return ("x", 1)
        if isinstance(node, (ast.Var, ast.IntLit)):
            if not self.iv_term_ok(node, xname):
                return None
            terms.append(node)
            return ("term",)
        if not isinstance(node, ast.Binary):
            return None
        if node.op == "*":
            a, b = node.left, node.right
            if isinstance(a, ast.Var) and a.name == xname and isinstance(b, ast.IntLit) and b.value > 0:
                return ("x", b.value)
            if isinstance(b, ast.Var) and b.name == xname and isinstance(a, ast.IntLit) and a.value > 0:
                return ("x", a.value)
            if isinstance(a, ast.Binary) and a.op == "*" and isinstance(b, ast.IntLit) and b.value > 0:
                ia, ib = a.left, a.right
                if isinstance(ia, ast.Var) and ia.name == xname and isinstance(ib, ast.IntLit) and ib.value > 0:
                    return ("x", ib.value * b.value)
                if isinstance(ib, ast.Var) and ib.name == xname and isinstance(ia, ast.IntLit) and ia.value > 0:
                    return ("x", ia.value * b.value)
            # a product with no x in it is a term of its own (i * 100, where i is the outer loop's)
            if not self.iv_term_ok(node, xname):
                return None
            terms.append(node)
            return ("term",)
        if node.op != "+":
            return None
        l = self.iv_affine(node.left, xname, terms)
        if l is None:
            return None
        r = self.iv_affine(node.right, xname, terms)
        if r is None:
            return None
        if l[0] == "x" and r[0] == "x":
            return None
        if l[0] == "x":
            return l
        if r[0] == "x":
            return r
        return ("term",)

    def iv_take(self, idx, xname, stride, arr, tab):
        """one access: give it a pointer, unless this (array, c, terms) already has one"""
        if idx is None or getattr(idx, "_iv_slot", 0):
            return
        terms = []
        r = self.iv_affine(idx, xname, terms)
        if r is None or r[0] != "x":
            return
        c = r[1]
        for e in tab:
            if e["c"] == c and e["arr"] == arr and len(e["terms"]) == len(terms) \
                    and all(x is y for x, y in zip(e["terms"], terms)):
                idx._iv_slot = e["slot"]
                return
        if len(tab) >= 8:
            return
        ty, size, base = self.module.amap[arr]
        esize = 4 if ty == "i32" else (1 if ty in ("i8", "u8") else 8)
        slot = self.ivnext
        self.ivnext += 1
        self.iv_used += 1
        stepslot = None
        if getattr(self, "iv_stepvar", None) is not None:
            # 0.61: one local per pointer holds the step in bytes, computed before the loop
            stepslot = self.ivnext
            self.ivnext += 1
            self.iv_used += 1
        tab.append(dict(slot=slot, step=c * stride * esize, x=xname, c=c, terms=terms, arr=arr,
                        ty=ty, size=size, base=base, stepslot=stepslot, esize=esize))
        idx._iv_slot = slot
        # 0.46: when the index range is proved, the pointer needs no check
        idx._iv_proved = self.iv_range(c, terms, size)

    def iv_walk(self, node, xname, stride, tab):
        if node is None:
            return
        if isinstance(node, ast.Index):
            self.iv_take(node.index, xname, stride, node.name, tab)
        if isinstance(node, (ast.Unary, ast.Cast)):
            self.iv_walk(node.value, xname, stride, tab)
        elif isinstance(node, ast.Binary):
            self.iv_walk(node.left, xname, stride, tab)
            self.iv_walk(node.right, xname, stride, tab)

    def iv_mark(self, stmts, xname, stride, tab):
        for st in stmts:
            if isinstance(st, ast.IndexAssign):
                self.iv_take(st.index, xname, stride, st.name, tab)
            elif isinstance(st, (ast.Let, ast.Assign, ast.Print, ast.ExprStmt, ast.Return)):
                self.iv_walk(st.value, xname, stride, tab)
            elif isinstance(st, ast.Block):
                self.iv_mark(st.stmts, xname, stride, tab)
            elif isinstance(st, ast.If):
                self.iv_walk(st.cond, xname, stride, tab)
                self.iv_mark(st.then.stmts, xname, stride, tab)
                o = st.other
                if o is not None:
                    self.iv_mark(o.stmts if isinstance(o, ast.Block) else [o], xname, stride, tab)

    # ---- 0.48: a dividend that is known not to be negative needs no sign fixup ----
    # `x / 2^k` and `x % 2^k` for a signed x cost a shift pair and a subtraction to fix up a negative
    # dividend. When the intervals say the dividend cannot be negative at this point, the fixup is not
    # emitted: the remainder is `x & (2^k - 1)` and the quotient is `x >> k`.

    def sg_expr(self, node, valid):
        if node is None:
            return
        if isinstance(node, ast.Binary):
            if valid and node.op in ("/", "%") and not getattr(node, "_nonneg", False):
                if not isinstance(node.left, ast.IntLit):
                    r = self.rng_expr(node.left)
                    if r is not None and r[0] >= 0:
                        node._nonneg = True
                    # 0.50: a dividend the branch's condition proved a multiple of 2^k divides
                    # exactly, so a plain arithmetic shift is the quotient whatever the sign
                    elif self.evenk and isinstance(node.left, ast.Var) \
                            and node.left.name == self.evenname and not getattr(node, "_even", False):
                        d = node.right
                        if isinstance(d, ast.IntLit):
                            v, k = d.value, 0
                            while v > 1:
                                v >>= 1
                                k += 1
                            if v == 1 and k <= self.evenk:
                                node._even = True
            self.sg_expr(node.left, valid)
            self.sg_expr(node.right, valid)
            return
        if isinstance(node, (ast.Unary, ast.Cast)):
            self.sg_expr(node.value, valid)
        elif isinstance(node, ast.Index):
            self.sg_expr(node.index, valid)

    def sg_even(self, cond, want):
        """(name, k) when the condition proves its variable a multiple of 2^k in the branch `want`
        selects (1 the then branch, 0 the else branch), else None. `x % 2^k == 0` proves it in the then
        branch and `x % 2^k != 0` in the else branch; a literal 0 on either side reads the same."""
        if not isinstance(cond, ast.Binary) or cond.op not in ("==", "!="):
            return None
        if (cond.op == "==" and want != 1) or (cond.op == "!=" and want != 0):
            return None
        l, r = cond.left, cond.right
        if isinstance(r, ast.IntLit) and r.value == 0:
            pass
        elif isinstance(l, ast.IntLit) and l.value == 0:
            l, r = r, l
        else:
            return None
        if not isinstance(l, ast.Binary) or l.op != "%":
            return None
        d = l.right
        if not isinstance(d, ast.IntLit) or d.value < 2 or d.value > 1073741824:
            return None
        v = d.value
        k = 0
        while v > 1:
            if v & 1:
                return None
            v >>= 1
            k += 1
        x = l.left
        if not isinstance(x, ast.Var):
            return None
        return (x.name, k)

    def sg_stmts(self, stmts, valid):
        """mark the divisions and remainders whose dividend cannot be negative, in statement order.
        `valid` goes false once something may have changed a value the intervals are about."""
        v = valid
        for st in stmts:
            if isinstance(st, (ast.Let, ast.Assign)):
                self.sg_expr(st.value, v)
                if any(name == st.name for name, lo, hi in self.ivstack):
                    v = False
                # a name the branch proved even is not even any more once something assigns it
                if self.evenk and st.name == self.evenname:
                    self.evenk = 0
            elif isinstance(st, (ast.Print, ast.ExprStmt, ast.Return)):
                self.sg_expr(st.value, v)
            elif isinstance(st, ast.IndexAssign):
                self.sg_expr(st.index, v)
                self.sg_expr(st.value, v)
            elif isinstance(st, ast.Block):
                v = self.sg_stmts(st.stmts, v)
            elif isinstance(st, ast.If):
                self.sg_expr(st.cond, v)
                keep = (self.evenname, self.evenk)
                self.evenname, self.evenk = None, 0
                e1 = self.sg_even(st.cond, 1) if v else None
                if e1 is not None:
                    self.evenname, self.evenk = e1
                self.sg_stmts(st.then.stmts, v)
                self.evenname, self.evenk = None, 0
                e0 = self.sg_even(st.cond, 0) if v else None
                if e0 is not None:
                    self.evenname, self.evenk = e0
                o = st.other
                if o is not None:
                    self.sg_stmts(o.stmts if isinstance(o, ast.Block) else [o], v)
                self.evenname, self.evenk = keep
                v = False
            elif isinstance(st, ast.While):
                v = False
        return v

    # ---- 0.49: an access with no pointer whose index range is proved needs no check either ----

    def rg_take(self, ix, size):
        """mark one access whose index range is proved; a slot tag already there means the access
        has a pointer and its check moved to the pointer"""
        if ix is None or getattr(ix, "_iv_slot", 0) or getattr(ix, "_rg_proved", False):
            return
        r = self.rng_expr(ix)
        if r is not None and r[0] >= 0 and r[1] < size:
            ix._rg_proved = True

    def rg_expr(self, node, valid, d=0):
        if node is None or d > 100:
            return
        if isinstance(node, ast.Index):
            if valid:
                ty, size, base = self.module.amap[node.name]
                self.rg_take(node.index, size)
            self.rg_expr(node.index, valid, d + 1)
            return
        if isinstance(node, (ast.Unary, ast.Cast)):
            self.rg_expr(node.value, valid, d + 1)
            return
        if isinstance(node, ast.Binary):
            self.rg_expr(node.left, valid, d + 1)
            self.rg_expr(node.right, valid, d + 1)

    def rg_stmts(self, stmts, valid, d=0):
        """mark the accesses whose index range is proved, in statement order. `valid` goes false once
        something may have changed a value the intervals are about."""
        if d > 100:
            return False
        v = valid
        for st in stmts:
            if isinstance(st, (ast.Let, ast.Assign)):
                self.rg_expr(st.value, v, d + 1)
                if any(name == st.name for name, lo, hi in self.ivstack):
                    v = False
            elif isinstance(st, (ast.Print, ast.ExprStmt, ast.Return)):
                self.rg_expr(st.value, v, d + 1)
            elif isinstance(st, ast.IndexAssign):
                if v:
                    ty, size, base = self.module.amap[st.name]
                    self.rg_take(st.index, size)
                self.rg_expr(st.index, v, d + 1)
                self.rg_expr(st.value, v, d + 1)
            elif isinstance(st, ast.Block):
                v = self.rg_stmts(st.stmts, v, d + 1)
            elif isinstance(st, ast.If):
                self.rg_expr(st.cond, v, d + 1)
                self.rg_stmts(st.then.stmts, v, d + 1)
                o = st.other
                if o is not None:
                    self.rg_stmts(o.stmts if isinstance(o, ast.Block) else [o], v, d + 1)
                v = False
            elif isinstance(st, ast.While):
                v = False
        return v

    def iv_plan(self, loop):
        """the loop's pointers, in the order they are met; empty when it does not qualify"""
        body = loop.body.stmts
        if not body:
            return []
        last = body[-1]
        if not isinstance(last, ast.Assign):
            return []
        val = last.value
        if not isinstance(val, ast.Binary) or val.op != "+":
            return []
        lv, rv = val.left, val.right
        if not isinstance(lv, ast.Var):
            return []
        if lv.name != last.name:
            return []
        self.iv_stepvar = None
        stride = 0
        if isinstance(rv, ast.IntLit):
            stride = rv.value
            if stride <= 0:
                return []
        else:
            # 0.61: `x = x + v` with v a local the body never writes. v is loop-invariant, so the
            # pointer still walks; its step in bytes is computed once before the loop
            if not isinstance(rv, ast.Var) or rv.ty != "i32" or rv.name == lv.name:
                return []
            try:
                if isinstance(self.resolve(rv.name)[1], tuple):
                    return []  # a global: its value can change under the loop
            except KeyError:
                return []  # declared inside the body, so it is not the loop's step
            if self.iv_assigns(body, rv.name, last):
                return []
            self.iv_stepvar = rv.name
        if self.iv_assigns(body, lv.name, last):
            return []
        if self.iv_declares(body, lv.name):
            return []
        self.ivbody = body
        self.ivlast = last
        tab = []
        self.iv_mark(body, lv.name, stride, tab)
        return tab

    def compile(self):
        for param in self.fn.params:
            self.scopes[0][param.name] = (param.type, len(self.scopes[0]))
        # 0.44: the pointer locals are numbered after the function's own, so no user local moves
        # 0.55: the v128 accumulator local sits after the lets and before the pointer locals
        self.ivnext = self.param_count + len(self.locals) + iv_count_lets(self.fn.body.stmts) + (1 if self.folding else 0) if self.folding else 0
        self.iv_used = 0
        self.ivstack = []
        self.evenname = None
        self.evenk = 0
        self.prev = None
        # 0.47: the last literal each of a few names was assigned, cleared at every branch and loop
        self.lits = {}
        self.block(self.fn.body, new_scope=False)
        # a function that returns a value must not fall off its end with nothing on
        # the stack, which is what an if/else that returns on both sides leaves
        stmts = self.fn.body.stmts
        if self.fn.ret is not None and stmts and not isinstance(stmts[-1], ast.Return):
            self.out += b"\x00"
        if self.folding:
            self.locals.append("v128")
        self.locals.extend(["i32"] * self.iv_used)
        groups = [(1, ty) for ty in self.locals]
        return groups, bytes(self.out)

    def block(self, block, new_scope=True):
        if new_scope:
            self.scopes.append({})
        stmts = block.stmts
        for index, stmt in enumerate(stmts):
            self.stmt(stmt)
            self.prev = stmt
            # after a statement that always transfers control, nothing is emitted, unless the
            # rest of the list declares a local: a local that is not declared would move every
            # local after it (0.33)
            if self.folding and terminates(stmt) and not any(has_let(s) for s in stmts[index + 1:]):
                break
        if new_scope:
            self.scopes.pop()

    def trapfree(self, node):
        """True when evaluating this expression cannot trap, which is what select needs (0.42): a division or a
        remainder by zero, an array read that fails its bounds check, and a call are not trap-free. Integer
        arithmetic in wasm wraps, so overflow is not a trap. The same rule as trapfree in compiler/src/05_emit.dw."""
        if isinstance(node, (ast.IntLit, ast.FloatLit, ast.BoolLit, ast.Var)):
            return True
        if isinstance(node, ast.Unary):
            return self.trapfree(node.value)
        if isinstance(node, ast.Cast):
            if (node.value.ty, node.type) in (("i32", "i64"), ("i64", "i32")):
                return self.trapfree(node.value)
            return False
        if isinstance(node, ast.Binary):
            if node.op in ("/", "%") and node.ty != "f64":
                # a divisor that is a constant other than 0 and -1 cannot trap: 0 divides by zero, and -1 can
                # overflow the smallest integer
                c = self.fold(node.right)
                if c is None or c == 0 or c == -1:
                    return False
                return self.trapfree(node.left)
            return self.trapfree(node.left) and self.trapfree(node.right)
        return False

    def select_pair(self, node):
        """`if c { x = a } else { x = b }` with one assignment of a trap-free expression in each arm, or None."""
        if node.other is None or not isinstance(node.other, ast.Block):
            return None
        if len(node.then.stmts) != 1 or len(node.other.stmts) != 1:
            return None
        a, b = node.then.stmts[0], node.other.stmts[0]
        if not isinstance(a, ast.Assign) or not isinstance(b, ast.Assign) or a.name != b.name:
            return None
        if a.value.ty != b.value.ty or not (self.trapfree(a.value) and self.trapfree(b.value)):
            return None
        return a, b

    def fill_loop(self, node):
        """0.52: `while i < N { a[i] = 0; i = i + 1 }` with N a literal, i starting at a literal the
        table still holds and 0 <= start <= N <= the array's length, is one memory.fill plus the
        counter set to N. Returns True when it emitted the loop."""
        cond = node.cond
        if not isinstance(cond, ast.Binary) or cond.op != "<" \
                or not isinstance(cond.left, ast.Var) or not isinstance(cond.right, ast.IntLit):
            return False
        name, n = cond.left.name, cond.right.value
        if n < 0 or n > 2147483647:
            return False
        body = node.body.stmts
        if len(body) != 2:
            return False
        store, step = body[0], body[1]
        if not isinstance(store, ast.IndexAssign) or not isinstance(store.index, ast.Var) \
                or store.index.name != name:
            return False
        lit = store.value
        neg = isinstance(lit, ast.Unary) and lit.op == "-" and isinstance(lit.value, ast.IntLit)
        if neg:
            lit = ast.IntLit(0, 0, -lit.value.value)
        if not isinstance(lit, ast.IntLit):
            return False
        if not isinstance(step, ast.Assign) or step.name != name:
            return False
        sv = step.value
        if not isinstance(sv, ast.Binary) or sv.op != "+" or not isinstance(sv.left, ast.Var) \
                or sv.left.name != name or not isinstance(sv.right, ast.IntLit) or sv.right.value != 1:
            return False
        ty, size, base = self.module.amap[store.name]
        if n > size:
            return False
        entry = self.lits.get(name)
        if not isinstance(entry, ast.IntLit):
            return False
        start = entry.value
        if start < 0 or start > n:
            return False
        esize = 4 if ty == "i32" else (1 if ty in ("i8", "u8") else 8)
        value = lit.value
        if value != 0:
            # 0.62: any other literal, four elements a store. memory.fill writes one byte value and a
            # literal other than 0 is not a repeated byte in an i32 element, so this is a v128 splat
            # and a store loop of 16 bytes an iteration. The count must be a multiple of four, so the
            # loop lands the counter exactly on n and the next loop can still start from it.
            if ty != "i32" or (n - start) % 4 != 0:
                return False
            _, index = self.resolve(name)
            gs = isinstance(index, tuple)
            def cget():
                self.emit(wasm.global_get(index[1]) if gs else wasm.local_get(index))
            def cset():
                self.emit(wasm.global_set(index[1]) if gs else wasm.local_set(index))
            self.emit(wasm.BLOCK + bytes([wasm.VOID]))
            self.emit(wasm.LOOP + bytes([wasm.VOID]))
            cget(); self.emit(wasm.i32_const(2)); self.emit(b"\x74")
            self.emit(wasm.i32_const(base)); self.emit(b"\x6a")
            self.emit(wasm.i32_const(value)); self.emit(b"\xfd\x11")
            self.emit(b"\xfd\x0b\x04\x00")           # v128.store, align 16, offset 0
            cget(); self.emit(wasm.i32_const(4)); self.emit(b"\x6a"); cset()
            cget(); self.emit(wasm.i32_const(n)); self.emit(b"\x48")   # i32.lt_s
            self.emit(b"\x0d\x00")                      # br_if 0
            self.emit(wasm.END); self.emit(wasm.END)
            self.lits.clear()
            self.lits[name] = ast.IntLit(0, 0, n)
            return True
        self.emit(wasm.i32_const(base + start * esize))
        self.emit(wasm.i32_const(0))
        self.emit(wasm.i32_const((n - start) * esize))
        self.emit(b"\xfc\x0b\x00")                # memory.fill, memory 0
        _, index = self.resolve(name)
        self.emit(wasm.i32_const(n))
        self.emit(wasm.global_set(index[1]) if isinstance(index, tuple) else wasm.local_set(index))
        # the loop leaves the counter at N, which is the literal the next loop can start from
        self.lits.clear()
        self.lits[name] = ast.IntLit(0, 0, n)
        return True

    def copy_loop(self, node):
        """0.52: `while i < N { b[i] = a[i]; i = i + 1 }` with N and the start literal, the same element
        size on both sides and 0 <= start <= N <= both lengths, is one memory.copy plus the counter set
        to N."""
        cond = node.cond
        if not isinstance(cond, ast.Binary) or cond.op != "<" \
                or not isinstance(cond.left, ast.Var) or not isinstance(cond.right, ast.IntLit):
            return False
        name, n = cond.left.name, cond.right.value
        if n < 0 or n > 2147483647:
            return False
        body = node.body.stmts
        if len(body) != 2:
            return False
        store, step = body[0], body[1]
        if not isinstance(store, ast.IndexAssign) or not isinstance(store.index, ast.Var) \
                or store.index.name != name:
            return False
        src = store.value
        if not isinstance(src, ast.Index) or not isinstance(src.index, ast.Var) \
                or src.index.name != name:
            return False
        if not isinstance(step, ast.Assign) or step.name != name:
            return False
        sv = step.value
        if not isinstance(sv, ast.Binary) or sv.op != "+" or not isinstance(sv.left, ast.Var) \
                or sv.left.name != name or not isinstance(sv.right, ast.IntLit) or sv.right.value != 1:
            return False
        dty, dsize, dbase = self.module.amap[store.name]
        sty, ssize, sbase = self.module.amap[src.name]
        if dty != sty or n > dsize or n > ssize:
            return False
        entry = self.lits.get(name)
        if not isinstance(entry, ast.IntLit):
            return False
        start = entry.value
        if start < 0 or start > n:
            return False
        esize = 4 if dty == "i32" else (1 if dty in ("i8", "u8") else 8)
        self.emit(wasm.i32_const(dbase + start * esize))
        self.emit(wasm.i32_const(sbase + start * esize))
        self.emit(wasm.i32_const((n - start) * esize))
        self.emit(b"\xfc\x0a\x00\x00")           # memory.copy, memory 0 to memory 0
        _, index = self.resolve(name)
        self.emit(wasm.i32_const(n))
        self.emit(wasm.global_set(index[1]) if isinstance(index, tuple) else wasm.local_set(index))
        # the loop leaves the counter at N, which is the literal the next loop can start from
        self.lits.clear()
        self.lits[name] = ast.IntLit(0, 0, n)
        return True

    def switch_chain(self, node):
        """0.56: `if x == L { ... } else { if x == L2 ... }`, the chain the parser writes for `switch`, is one
        br_table when at least three labels fit a table of 64 slots or fewer and no more than four times the
        number of cases. A hole in the table goes to the else part, and a chain with no else part leaves the
        switch. Anything else stays a chain."""
        dbg = os.environ.get("DASM_SWDBG")
        def no(why):
            if dbg:
                print("switch_chain: %s" % why)
            return False
        cond = node.cond
        if not isinstance(cond, ast.Binary) or cond.op != "==":
            return no("cond not ==")
        if not isinstance(cond.left, ast.Var) or not isinstance(cond.right, ast.IntLit):
            return no("cond shape")
        subject = cond.left.name
        labels = []
        bodies = []
        els = []
        cur = node
        while True:
            c = cur.cond
            if not isinstance(c, ast.Binary) or c.op != "==":
                return no("case cond")
            if not isinstance(c.left, ast.Var) or not isinstance(c.right, ast.IntLit):
                return no("case shape")
            if c.left.name != subject:
                return no("subject changed")
            v = c.right.value
            if v < 0 or v > 2147483647:
                return no("label range")
            labels.append(v)
            bodies.append(cur.then.stmts)
            if len(labels) > 16:
                return no("too many cases")
            o = cur.other
            if o is None:
                break
            if not isinstance(o, ast.Block):
                return no("else is not a block")
            if not o.stmts:
                break
            if isinstance(o.stmts[0], ast.If) and len(o.stmts) == 1:
                cur = o.stmts[0]
                continue
            els = o.stmts
            break
        n = len(labels)
        if n < 3:
            return no("only %d cases" % n)
        lo, hi = min(labels), max(labels)
        if hi - lo + 1 > 64 or hi - lo + 1 > 4 * n:
            return no("table too big")
        def slot(v):
            for j, lab in enumerate(labels):
                if lab == v:
                    return j
            return n
        self.emit(b"\x02\x40")                    # block, the exit every case leaves through
        if els:
            self.emit(b"\x02\x40")                # block, the else part
        for _ in range(n):
            self.emit(b"\x02\x40")
        self.expr(node.cond.left)                 # the subject, read once
        if lo:
            self.emit(wasm.i32_const(lo))
            self.emit(b"\x6b")                    # i32.sub
        self.emit(b"\x0e" + wasm.uleb(hi - lo + 1)
                  + b"".join(wasm.uleb(slot(v)) for v in range(lo, hi + 1))
                  + wasm.uleb(n))
        for i, body in enumerate(bodies):
            self.emit(b"\x0b")                    # the end of case i's block
            self.block(ast.Block(0, 0, body))
            if i + 1 < n or els:
                self.emit(b"\x0c" + wasm.uleb((n - 1 - i) + (1 if els else 0)))
        if els:
            self.emit(b"\x0b")
            self.block(ast.Block(0, 0, els))
        self.emit(b"\x0b")
        self.lits.clear()
        return True

    def simd_f64_elem(self, node):
        """0.68: `while i < N { b[i] = a[i] * K1 + K2; i = i + 1 }` over two f64 arrays: two elements an iteration,
        the K1 splat in the preheader, one v128.load, f64x2.mul, a splat of K2, f64x2.add and one v128.store. A
        remainder runs scalar through the same pointers, so no index arithmetic is needed."""
        cond = node.cond
        if not isinstance(cond, ast.Binary) or cond.op != "<" \
                or not isinstance(cond.left, ast.Var) or not isinstance(cond.right, ast.IntLit):
            return False
        name, n = cond.left.name, cond.right.value
        if n < 1 or n > 1073741820:
            return False
        body = node.body.stmts
        if len(body) != 2:
            return False
        store, step = body[0], body[1]
        if not isinstance(store, ast.IndexAssign) or not isinstance(step, ast.Assign) or step.name != name:
            return False
        sv = step.value
        if not isinstance(sv, ast.Binary) or sv.op != "+" or not isinstance(sv.left, ast.Var) \
                or sv.left.name != name or not isinstance(sv.right, ast.IntLit) or sv.right.value != 1:
            return False
        if not isinstance(store.index, ast.Var) or store.index.name != name:
            return False
        dty, dsize, dbase_rel = self.module.amap[store.name]
        if dty != "f64":
            return False
        ex = store.value
        if not isinstance(ex, ast.Binary) or ex.op != "+":
            return False
        mul, k2 = ex.left, ex.right
        k2 = float_lit(k2)
        if not isinstance(mul, ast.Binary) or mul.op != "*" or k2 is None:
            return False
        rd, k1 = mul.left, mul.right
        k1 = float_lit(k1)
        if not isinstance(rd, ast.Index) or k1 is None:
            return False
        if not isinstance(rd.index, ast.Var) or rd.index.name != name:
            return False
        sty, ssize, sbase_rel = self.module.amap[rd.name]
        if sty != "f64" or n > ssize or n > dsize:
            return False
        entry = self.lits.get(name)
        if not isinstance(entry, ast.IntLit):
            return False
        start = entry.value
        if start < 0 or start > n:
            return False
        sbase = sbase_rel
        dbase = dbase_rel
        vend = start + ((n - start) // 2) * 2
        _, kslot = self.resolve(name)
        vec = self.param_count + 5 + iv_count_lets(self.fn.body.stmts)
        sp = self.ivnext
        self.ivnext += 2
        self.iv_used += 2
        dp = sp + 1
        kset = wasm.local_set(kslot) if isinstance(kslot, int) else wasm.global_set(kslot[1])
        self.emit(wasm.i32_const(sbase + start * elem_bytes("f64")))
        self.emit(wasm.local_set(sp))
        self.emit(wasm.i32_const(dbase + start * elem_bytes("f64")))
        self.emit(wasm.local_set(dp))
        self.emit(wasm.f64_const(k1.value))
        self.emit(b"\xfd\x14")                  # f64x2.splat
        self.emit(wasm.local_set(vec))
        self.emit(b"\x02\x40")
        self.emit(b"\x03\x40")
        self.emit(wasm.local_get(sp))
        self.emit(wasm.i32_const(sbase + vend * elem_bytes("f64")))
        self.emit(b"\x4f")                      # i32.ge_u
        self.emit(b"\x0d\x01")                  # br_if 1
        self.emit(wasm.local_get(dp))
        self.emit(wasm.local_get(sp))
        self.emit(b"\xfd\x00\x00\x00")          # v128.load align=0 offset=0
        self.emit(wasm.local_get(vec))
        self.emit(b"\xfd\xf2\x01")              # f64x2.mul
        self.emit(wasm.f64_const(k2.value))
        self.emit(b"\xfd\x14")                  # f64x2.splat
        self.emit(b"\xfd\xf0\x01")              # f64x2.add
        self.emit(b"\xfd\x0b\x00\x00")          # v128.store align=0 offset=0
        self.emit(wasm.local_get(sp))
        self.emit(wasm.i32_const(16))
        self.emit(b"\x6a")
        self.emit(wasm.local_set(sp))
        self.emit(wasm.local_get(dp))
        self.emit(wasm.i32_const(16))
        self.emit(b"\x6a")
        self.emit(wasm.local_set(dp))
        self.emit(b"\x0c\x00")
        self.emit(b"\x0b\x0b")
        if vend != n:
            self.emit(b"\x02\x40")
            self.emit(b"\x03\x40")
            self.emit(wasm.local_get(sp))
            self.emit(wasm.i32_const(sbase + n * elem_bytes("f64")))
            self.emit(b"\x4f")
            self.emit(b"\x0d\x01")
            self.emit(wasm.local_get(dp))
            self.emit(wasm.local_get(sp))
            self.emit(b"\x2b\x00\x00")          # f64.load align=0 offset=0
            self.emit(wasm.f64_const(k1.value))
            self.emit(b"\xa2")                  # f64.mul
            self.emit(wasm.f64_const(k2.value))
            self.emit(b"\xa0")                  # f64.add
            self.emit(b"\x39\x00\x00")          # f64.store align=0 offset=0
            self.emit(wasm.local_get(sp))
            self.emit(wasm.i32_const(8))
            self.emit(b"\x6a")
            self.emit(wasm.local_set(sp))
            self.emit(wasm.local_get(dp))
            self.emit(wasm.i32_const(8))
            self.emit(b"\x6a")
            self.emit(wasm.local_set(dp))
            self.emit(b"\x0c\x00")
            self.emit(b"\x0b\x0b")
        self.emit(wasm.i32_const(n))
        self.emit(kset)
        self.lits.clear()
        self.lits[name] = ast.IntLit(0, 0, n)
        return True

    def idx_off(self, e, name, op):
        return isinstance(e, ast.Binary) and e.op == op and isinstance(e.left, ast.Var) \
            and e.left.name == name and isinstance(e.right, ast.IntLit) and e.right.value == 1

    def simd_f64_stencil(self, node):
        """0.68: `while i < N { b[i] = a[i-1] + a[i] * K + a[i+1]; i = i + 1 }` over two f64 arrays: two elements an
        iteration from three overlapping unaligned loads at -8, 0 and +8 from the source pointer, f64x2.mul by the
        splat and two f64x2.add in the same order as the scalar expression, one v128.store. A remainder runs scalar
        through the same pointers. The bound has to leave the third load inside the source array."""
        cond = node.cond
        if not isinstance(cond, ast.Binary) or cond.op != "<" \
                or not isinstance(cond.left, ast.Var) or not isinstance(cond.right, ast.IntLit):
            return False
        name, n = cond.left.name, cond.right.value
        if n < 2 or n > 1073741816:
            return False
        body = node.body.stmts
        if len(body) != 2:
            return False
        store, step = body[0], body[1]
        if not isinstance(store, ast.IndexAssign) or not isinstance(step, ast.Assign) or step.name != name:
            return False
        sv = step.value
        if not isinstance(sv, ast.Binary) or sv.op != "+" or not isinstance(sv.left, ast.Var) \
                or sv.left.name != name or not isinstance(sv.right, ast.IntLit) or sv.right.value != 1:
            return False
        if not isinstance(store.index, ast.Var) or store.index.name != name:
            return False
        dty, dsize, dbase_rel = self.module.amap[store.name]
        if dty != "f64":
            return False
        ex = store.value
        if not isinstance(ex, ast.Binary) or ex.op != "+":
            return False
        pair, hi = ex.left, ex.right
        if not isinstance(pair, ast.Binary) or pair.op != "+":
            return False
        lo, mul = pair.left, pair.right
        if not isinstance(mul, ast.Binary) or mul.op != "*":
            return False
        mid, k = mul.left, mul.right
        k = float_lit(k)
        if k is None:
            return False
        if not isinstance(lo, ast.Index) or not isinstance(mid, ast.Index) or not isinstance(hi, ast.Index):
            return False
        if not self.idx_off(lo.index, name, "-") or not self.idx_off(hi.index, name, "+"):
            return False
        if not isinstance(mid.index, ast.Var) or mid.index.name != name:
            return False
        if lo.name != mid.name or hi.name != mid.name:
            return False
        sty, ssize, sbase_rel = self.module.amap[mid.name]
        if sty != "f64" or n + 1 > ssize or n > dsize or sbase_rel == dbase_rel:
            return False
        entry = self.lits.get(name)
        if not isinstance(entry, ast.IntLit):
            return False
        start = entry.value
        if start < 1 or start > n:
            return False
        sbase = sbase_rel
        dbase = dbase_rel
        vend = start + ((n - start) // 2) * 2
        _, kslot = self.resolve(name)
        vec = self.param_count + 5 + iv_count_lets(self.fn.body.stmts)
        sp = self.ivnext
        self.ivnext += 2
        self.iv_used += 2
        dp = sp + 1
        kset = wasm.local_set(kslot) if isinstance(kslot, int) else wasm.global_set(kslot[1])
        self.emit(wasm.i32_const(sbase + start * elem_bytes("f64")))
        self.emit(wasm.local_set(sp))
        self.emit(wasm.i32_const(dbase + start * elem_bytes("f64")))
        self.emit(wasm.local_set(dp))
        self.emit(wasm.f64_const(k.value))
        self.emit(b"\xfd\x14")                  # f64x2.splat
        self.emit(wasm.local_set(vec))
        self.emit(b"\x02\x40")
        self.emit(b"\x03\x40")
        self.emit(wasm.local_get(sp))
        self.emit(wasm.i32_const(sbase + vend * elem_bytes("f64")))
        self.emit(b"\x4f")                      # i32.ge_u
        self.emit(b"\x0d\x01")                  # br_if 1
        self.emit(wasm.local_get(dp))
        self.emit(wasm.local_get(sp))
        self.emit(wasm.i32_const(8))
        self.emit(b"\x6b")                      # i32.sub
        self.emit(b"\xfd\x00\x00\x00")          # v128.load a[i-1], a[i]
        self.emit(wasm.local_get(sp))
        self.emit(b"\xfd\x00\x00\x00")          # v128.load a[i], a[i+1]
        self.emit(wasm.local_get(vec))
        self.emit(b"\xfd\xf2\x01")              # f64x2.mul
        self.emit(b"\xfd\xf0\x01")              # f64x2.add
        self.emit(wasm.local_get(sp))
        self.emit(wasm.i32_const(8))
        self.emit(b"\x6a")                      # i32.add
        self.emit(b"\xfd\x00\x00\x00")          # v128.load a[i+1], a[i+2]
        self.emit(b"\xfd\xf0\x01")              # f64x2.add
        self.emit(b"\xfd\x0b\x00\x00")          # v128.store align=0 offset=0
        self.emit(wasm.local_get(sp))
        self.emit(wasm.i32_const(16))
        self.emit(b"\x6a")
        self.emit(wasm.local_set(sp))
        self.emit(wasm.local_get(dp))
        self.emit(wasm.i32_const(16))
        self.emit(b"\x6a")
        self.emit(wasm.local_set(dp))
        self.emit(b"\x0c\x00")
        self.emit(b"\x0b\x0b")
        if vend != n:
            self.emit(b"\x02\x40")
            self.emit(b"\x03\x40")
            self.emit(wasm.local_get(sp))
            self.emit(wasm.i32_const(sbase + n * elem_bytes("f64")))
            self.emit(b"\x4f")
            self.emit(b"\x0d\x01")
            self.emit(wasm.local_get(dp))
            self.emit(wasm.local_get(sp))
            self.emit(wasm.i32_const(8))
            self.emit(b"\x6b")
            self.emit(b"\x2b\x00\x00")          # f64.load a[i-1]
            self.emit(wasm.local_get(sp))
            self.emit(b"\x2b\x00\x00")          # f64.load a[i]
            self.emit(wasm.f64_const(k.value))
            self.emit(b"\xa2")                  # f64.mul
            self.emit(b"\xa0")                  # f64.add
            self.emit(wasm.local_get(sp))
            self.emit(wasm.i32_const(8))
            self.emit(b"\x6a")
            self.emit(b"\x2b\x00\x00")          # f64.load a[i+1]
            self.emit(b"\xa0")                  # f64.add
            self.emit(b"\x39\x00\x00")          # f64.store align=0 offset=0
            self.emit(wasm.local_get(sp))
            self.emit(wasm.i32_const(8))
            self.emit(b"\x6a")
            self.emit(wasm.local_set(sp))
            self.emit(wasm.local_get(dp))
            self.emit(wasm.i32_const(8))
            self.emit(b"\x6a")
            self.emit(wasm.local_set(dp))
            self.emit(b"\x0c\x00")
            self.emit(b"\x0b\x0b")
        self.emit(wasm.i32_const(n))
        self.emit(kset)
        self.lits.clear()
        self.lits[name] = ast.IntLit(0, 0, n)
        return True

    def simd_byte_sum(self, node):
        """0.67: `while i < N { s = s + a[i]; i = i + 1 }` over a byte array: v128.load sixteen bytes, the two
        pairwise widening steps and i32x4.add into a v128 accumulator. A u8 array widens unsigned, an i8 array
        signed. The four lanes are summed at the end. 0.68.1: a scalar tail takes the rest, so any literal N works."""
        cond = node.cond
        if not isinstance(cond, ast.Binary) or cond.op != "<" \
                or not isinstance(cond.left, ast.Var) or not isinstance(cond.right, ast.IntLit):
            return False
        name, n = cond.left.name, cond.right.value
        if n < 1 or n > 1073741808:
            return False
        body = node.body.stmts
        if len(body) != 2:
            return False
        add, step = body[0], body[1]
        if not isinstance(add, ast.Assign) or not isinstance(step, ast.Assign) or step.name != name:
            return False
        sv = step.value
        if not isinstance(sv, ast.Binary) or sv.op != "+" or not isinstance(sv.left, ast.Var) \
                or sv.left.name != name or not isinstance(sv.right, ast.IntLit) or sv.right.value != 1:
            return False
        av = add.value
        if not isinstance(av, ast.Binary) or av.op != "+":
            return False
        acc, rd = av.left, av.right
        if not isinstance(acc, ast.Var) or acc.name != add.name or acc.name == name or acc.ty != "i32":
            return False
        if not isinstance(rd, ast.Index) or not isinstance(rd.index, ast.Var) or rd.index.name != name:
            return False
        ty, size, base = self.module.amap[rd.name]
        if ty == "i8":
            wide1, wide2 = b"\xfd\x7c", b"\xfd\x7e"   # extadd_pairwise signed
            sload = b"\x2c\x00\x00"                    # i32.load8_s
        elif ty == "u8":
            wide1, wide2 = b"\xfd\x7d", b"\xfd\x7f"   # extadd_pairwise unsigned
            sload = b"\x2d\x00\x00"                    # i32.load8_u
        else:
            return False
        if n > size:
            return False
        entry = self.lits.get(name)
        if not isinstance(entry, ast.IntLit):
            return False
        start = entry.value
        if start < 0 or start > n:
            return False
        vend = start + ((n - start) // 16) * 16
        _, kslot = self.resolve(name)
        _, sslot = self.resolve(acc.name)
        vec = self.param_count + 5 + iv_count_lets(self.fn.body.stmts)
        ptr = self.ivnext
        self.ivnext += 1
        self.iv_used += 1
        kset = wasm.local_set(kslot) if isinstance(kslot, int) else wasm.global_set(kslot[1])
        sset = wasm.local_set(sslot) if isinstance(sslot, int) else wasm.global_set(sslot[1])
        sget = wasm.local_get(sslot) if isinstance(sslot, int) else wasm.global_get(sslot[1])
        self.emit(wasm.i32_const(base + start))
        self.emit(wasm.local_set(ptr))
        self.emit(b"\xfd\x0c" + b"\x00" * 16)   # v128.const i32x4 0 0 0 0
        self.emit(wasm.local_set(vec))
        self.emit(b"\x02\x40")
        self.emit(b"\x03\x40")
        self.emit(wasm.local_get(ptr))
        self.emit(wasm.i32_const(base + vend))
        self.emit(b"\x4f")
        self.emit(b"\x0d\x01")
        self.emit(wasm.local_get(vec))
        self.emit(wasm.local_get(ptr))
        self.emit(b"\xfd\x00\x00\x00")          # v128.load align=0 offset=0
        self.emit(wide1)
        self.emit(wide2)
        self.emit(b"\xfd\xae\x01")              # i32x4.add
        self.emit(wasm.local_set(vec))
        self.emit(wasm.local_get(ptr))
        self.emit(wasm.i32_const(16))
        self.emit(b"\x6a")
        self.emit(wasm.local_set(ptr))
        self.emit(b"\x0c\x00")
        self.emit(b"\x0b\x0b")
        self.emit(sget)
        for lane in range(4):
            self.emit(wasm.local_get(vec))
            self.emit(b"\xfd\x1b" + bytes([lane]))
            self.emit(b"\x6a")
        self.emit(sset)
        if vend != n:
            # 0.68.1: the scalar tail takes the rest, so any literal N takes the vector path
            self.emit(b"\x02\x40")              # block
            self.emit(b"\x03\x40")              # loop
            self.emit(wasm.local_get(ptr))
            self.emit(wasm.i32_const(base + n))
            self.emit(b"\x4f")                  # i32.ge_u
            self.emit(b"\x0d\x01")              # br_if 1
            self.emit(sget)
            self.emit(wasm.local_get(ptr))
            self.emit(sload)
            self.emit(b"\x6a")                  # i32.add
            self.emit(sset)
            self.emit(wasm.local_get(ptr))
            self.emit(wasm.i32_const(1))
            self.emit(b"\x6a")                  # i32.add
            self.emit(wasm.local_set(ptr))
            self.emit(b"\x0c\x00")              # br 0
            self.emit(b"\x0b\x0b")              # end, end
        self.emit(wasm.i32_const(n))
        self.emit(kset)
        self.lits.clear()
        self.lits[name] = ast.IntLit(0, 0, n)
        return True

    def simd_byte_count(self, node):
        """0.67: `while i < N { if a[i] >= K { hits = hits + 1 } i = i + 1 }` over a u8 array, N a literal multiple
        of sixteen, counts sixteen bytes an iteration: v128.load, i8x16.splat of K, i8x16.ge_u, v128.and with ones
        (a true lane is 0xFF), the two pairwise widening steps and i32x4.add into a v128 accumulator. The four lanes
        are summed at the end. A run that is not a whole number of sixteen stays scalar."""
        cond = node.cond
        if not isinstance(cond, ast.Binary) or cond.op != "<" \
                or not isinstance(cond.left, ast.Var) or not isinstance(cond.right, ast.IntLit):
            return False
        name, n = cond.left.name, cond.right.value
        if n < 1 or n > 1073741808:
            return False
        body = node.body.stmts
        if len(body) != 2:
            return False
        ifn, step = body[0], body[1]
        if not isinstance(ifn, ast.If) or ifn.other is not None:
            return False
        if not isinstance(step, ast.Assign) or step.name != name:
            return False
        sv = step.value
        if not isinstance(sv, ast.Binary) or sv.op != "+" or not isinstance(sv.left, ast.Var) \
                or sv.left.name != name or not isinstance(sv.right, ast.IntLit) or sv.right.value != 1:
            return False
        bc = ifn.cond
        if not isinstance(bc, ast.Binary) or bc.op != ">=":
            return False
        ix, kk = bc.left, bc.right
        kv = int_lit_value(kk)
        if not isinstance(ix, ast.Index) or kv is None:
            return False
        if not isinstance(ix.index, ast.Var) or ix.index.name != name:
            return False
        ty, size, base = self.module.amap[ix.name]
        if ty == "i8":
            cmpop = b"\xfd\x2b"            # i8x16.ge_s
            sload, scmp = b"\x2c\x00\x00", b"\x4e"   # i32.load8_s, i32.ge_s
            if kv < -128 or kv > 127:
                return False
        elif ty == "u8":
            cmpop = b"\xfd\x2c"            # i8x16.ge_u
            sload, scmp = b"\x2d\x00\x00", b"\x4f"   # i32.load8_u, i32.ge_u
            if kv < 0 or kv > 255:
                return False
        else:
            return False
        if n > size:
            return False
        then = ifn.then.stmts
        if len(then) != 1:
            return False
        inc = then[0]
        if not isinstance(inc, ast.Assign) or inc.name == name:
            return False
        hv = inc.value
        if not isinstance(hv, ast.Binary) or hv.op != "+" or not isinstance(hv.left, ast.Var) \
                or hv.left.name != inc.name or not isinstance(hv.right, ast.IntLit) or hv.right.value != 1:
            return False
        entry = self.lits.get(name)
        if not isinstance(entry, ast.IntLit):
            return False
        start = entry.value
        if start < 0 or start > n:
            return False
        _, kslot = self.resolve(name)
        _, hslot = self.resolve(inc.name)
        vec = self.param_count + 5 + iv_count_lets(self.fn.body.stmts)
        ptr = self.ivnext
        self.ivnext += 1
        self.iv_used += 1
        kset = wasm.local_set(kslot) if isinstance(kslot, int) else wasm.global_set(kslot[1])
        hset = wasm.local_set(hslot) if isinstance(hslot, int) else wasm.global_set(hslot[1])
        hget = wasm.local_get(hslot) if isinstance(hslot, int) else wasm.global_get(hslot[1])
        self.emit(wasm.i32_const(base + start))
        self.emit(wasm.local_set(ptr))
        self.emit(b"\xfd\x0c" + b"\x00" * 16)   # v128.const i32x4 0 0 0 0
        self.emit(wasm.local_set(vec))
        self.emit(b"\x02\x40")                  # block
        self.emit(b"\x03\x40")                  # loop
        vend = start + ((n - start) // 16) * 16
        self.emit(wasm.local_get(ptr))
        self.emit(wasm.i32_const(base + vend))
        self.emit(b"\x4f")                      # i32.ge_u
        self.emit(b"\x0d\x01")                  # br_if 1
        self.emit(wasm.local_get(vec))
        self.emit(wasm.local_get(ptr))
        self.emit(b"\xfd\x00\x00\x00")          # v128.load align=0 offset=0
        self.emit(wasm.i32_const(kv))
        self.emit(b"\xfd\x0f")                  # i8x16.splat
        self.emit(cmpop)                        # i8x16.ge_s or ge_u
        self.emit(b"\xfd\x0c" + b"\x01" * 16)   # v128.const i8x16 1 ... 1
        self.emit(b"\xfd\x4e")                  # v128.and
        self.emit(b"\xfd\x7d")                  # i16x8.extadd_pairwise_i8x16_u
        self.emit(b"\xfd\x7f")                  # i32x4.extadd_pairwise_i16x8_u
        self.emit(b"\xfd\xae\x01")              # i32x4.add
        self.emit(wasm.local_set(vec))
        self.emit(wasm.local_get(ptr))
        self.emit(wasm.i32_const(16))
        self.emit(b"\x6a")                      # i32.add
        self.emit(wasm.local_set(ptr))
        self.emit(b"\x0c\x00")                  # br 0
        self.emit(b"\x0b\x0b")                  # end, end
        self.emit(hget)
        for lane in range(4):
            self.emit(wasm.local_get(vec))
            self.emit(b"\xfd\x1b" + bytes([lane]))  # i32x4.extract_lane
            self.emit(b"\x6a")                  # i32.add
        if vend != n:
            # 0.67.2: the scalar tail takes the rest, so any literal N takes the vector path
            self.emit(b"\x02\x40")              # block
            self.emit(b"\x03\x40")              # loop
            self.emit(wasm.local_get(ptr))
            self.emit(wasm.i32_const(base + n))
            self.emit(b"\x4f")                  # i32.ge_u
            self.emit(b"\x0d\x01")              # br_if 1
            self.emit(hget)
            self.emit(wasm.local_get(ptr))
            self.emit(sload)
            self.emit(wasm.i32_const(kv))
            self.emit(scmp)
            self.emit(b"\x6a")                  # i32.add
            self.emit(hset)
            self.emit(wasm.local_get(ptr))
            self.emit(wasm.i32_const(1))
            self.emit(b"\x6a")                  # i32.add
            self.emit(wasm.local_set(ptr))
            self.emit(b"\x0c\x00")              # br 0
            self.emit(b"\x0b\x0b")              # end, end
        self.emit(hset)
        self.emit(wasm.i32_const(n))
        self.emit(kset)
        self.lits.clear()
        self.lits[name] = ast.IntLit(0, 0, n)
        return True

    def simd_loop(self, node):
        """0.55: `while k < N { s = s + a[k]; k = k + 1 }` with N a literal multiple of four, k starting at
        a literal the table still holds, a an i32 array and s an i32 accumulator other than k, adds four
        elements an iteration with i32x4.add and sums the four lanes at the end. A pointer walks the array
        so the loop carries no multiply, and the counter is set to N where the loop would have left it."""
        cond = node.cond
        if not isinstance(cond, ast.Binary) or cond.op != "<" \
                or not isinstance(cond.left, ast.Var) or not isinstance(cond.right, ast.IntLit):
            return False
        name, n = cond.left.name, cond.right.value
        if n < 4 or n > 1073741820 or n % 4 != 0:
            return False
        body = node.body.stmts
        if len(body) != 2:
            return False
        add, step = body[0], body[1]
        if not isinstance(add, ast.Assign) or not isinstance(step, ast.Assign) or step.name != name:
            return False
        av = add.value
        if not isinstance(av, ast.Binary) or av.op != "+":
            return False
        acc, rd = av.left, av.right
        if not isinstance(acc, ast.Var) or acc.name != add.name or acc.name == name:
            return False
        if acc.ty != "i32" or not isinstance(rd, ast.Index):
            return False
        if not isinstance(rd.index, ast.Var) or rd.index.name != name:
            return False
        ty, size, base = self.module.amap[rd.name]
        if ty != "i32" or n > size:
            return False
        sv = step.value
        if not isinstance(sv, ast.Binary) or sv.op != "+" or not isinstance(sv.left, ast.Var) \
                or sv.left.name != name or not isinstance(sv.right, ast.IntLit) or sv.right.value != 1:
            return False
        entry = self.lits.get(name)
        if not isinstance(entry, ast.IntLit):
            return False
        start = entry.value
        if start < 0 or start > n or (n - start) % 4 != 0:
            return False
        _, kslot = self.resolve(name)
        _, sslot = self.resolve(acc.name)
        vec = self.param_count + 5 + iv_count_lets(self.fn.body.stmts)
        ptr = self.ivnext
        self.ivnext += 1
        self.iv_used += 1
        kset = wasm.local_set(kslot) if isinstance(kslot, int) else wasm.global_set(kslot[1])
        kget = wasm.local_get(kslot) if isinstance(kslot, int) else wasm.global_get(kslot[1])
        sset = wasm.local_set(sslot) if isinstance(sslot, int) else wasm.global_set(sslot[1])
        sget = wasm.local_get(sslot) if isinstance(sslot, int) else wasm.global_get(sslot[1])
        self.emit(b"\xfd\x0c" + b"\x00" * 16)   # v128.const i32x4 0 0 0 0
        self.emit(wasm.local_set(vec))
        self.emit(wasm.i32_const(base + start * elem_bytes("i32")))
        self.emit(wasm.local_set(ptr))
        self.emit(b"\x02\x40")                  # block
        self.emit(b"\x03\x40")                  # loop
        self.emit(wasm.local_get(ptr))
        self.emit(wasm.i32_const(base + n * elem_bytes("i32")))
        self.emit(b"\x4f")                      # i32.ge_u
        self.emit(b"\x0d\x01")                  # br_if 1
        self.emit(wasm.local_get(vec))
        self.emit(wasm.local_get(ptr))
        self.emit(b"\xfd\x00\x02\x00")          # v128.load align=2 offset=0
        self.emit(b"\xfd\xae\x01")              # i32x4.add
        self.emit(wasm.local_set(vec))
        self.emit(wasm.local_get(ptr))
        self.emit(wasm.i32_const(16))
        self.emit(b"\x6a")                      # i32.add
        self.emit(wasm.local_set(ptr))
        self.emit(b"\x0c\x00")                  # br 0
        self.emit(b"\x0b\x0b")                  # end, end
        self.emit(wasm.i32_const(n))
        self.emit(kset)
        self.emit(sget)
        for lane in range(4):
            self.emit(wasm.local_get(vec))
            self.emit(b"\xfd\x1b" + bytes([lane]))  # i32x4.extract_lane
            self.emit(b"\x6a")                  # i32.add
        self.emit(sset)
        # the loop leaves the counter at N, which is the literal the next loop can start from
        self.lits.clear()
        self.lits[name] = ast.IntLit(0, 0, n)
        return True

    def stmt(self, node):
        self.dv = (0, 0, 0)
        if isinstance(node, ast.Let) and node.name2 is not None:
            # 0.57: two results come back with the second on top, so the second name is set first
            self.expr(node.value)
            first = self.allocate(node.name, node.ty)
            second = self.allocate(node.name2, node.ret2_ty)
            self.emit(wasm.local_set(second))
            self.emit(wasm.local_set(first))
            self.lits.clear()
        elif isinstance(node, ast.Let):
            self.lit_note(node.name, node.value)
            self.expr(node.value)
            index = self.allocate(node.name, node.ty)
            self.emit(wasm.local_set(index))
        elif isinstance(node, ast.Assign):
            self.lit_note(node.name, node.value)
            ty, index = self.resolve(node.name)
            self.expr(node.value)
            self.emit(wasm.global_set(index[1]) if isinstance(index, tuple) else wasm.local_set(index))
        elif isinstance(node, ast.IndexAssign):
            ty = self.array_address(node)
            self.expr(node.value)
            if ty == "i32":
                self.emit(b"\x36\x02\x00")
            elif ty in ("i8", "u8"):
                self.emit(b"\x3a\x00\x00")
            else:
                self.emit(b"\x39\x03\x00" if ty == "f64" else b"\x37\x03\x00")
        elif isinstance(node, ast.Print):
            self.expr(node.value)
            helper = "print_i32" if node.value.ty == "i32" else "print_i64"
            self.emit(wasm.call(self.module.helpers[helper]))
        elif self.folding and isinstance(node, ast.Return) and getattr(node, "tail", False) \
                and isinstance(node.value, ast.Call):
            for arg in node.value.args:
                self.expr(arg)
            self.emit(b"\x12" + wasm.uleb(self.module.user[node.value.name]))
        elif isinstance(node, ast.Return):
            if node.value2 is not None:
                self.expr(node.value)
                self.expr(node.value2)
            elif node.value is not None:
                self.expr(node.value)
            self.emit(wasm.RETURN)
        elif self.folding and isinstance(node, ast.If) and isinstance(node.cond, ast.IntLit) and not (
                (node.other is not None and node.cond.value != 0 and has_let(node.other))
                or (node.cond.value == 0 and any(has_let(s) for s in node.then.stmts))):
            # an if on a literal emits only the branch that runs (0.33)
            if node.cond.value != 0:
                self.block(node.then)
            elif node.other is not None:
                if isinstance(node.other, ast.If):
                    self.stmt(node.other)
                else:
                    self.block(node.other)
        elif self.folding and isinstance(node, ast.If) and self.select_pair(node) is not None:
            # 0.42: both arms are one assignment of a trap-free expression, so this is `x = select(a, b, c)`.
            # select takes the two values and then the condition, so the condition is emitted last.
            a, b = self.select_pair(node)
            self.expr(a.value)
            self.expr(b.value)
            self.expr(node.cond)
            self.emit(wasm.SELECT)
            ty, index = self.resolve(a.name)
            self.emit(wasm.global_set(index[1]) if isinstance(index, tuple) else wasm.local_set(index))
        elif isinstance(node, ast.If):
            # 0.56: a chain of `x == literal` comparisons on one name is one br_table
            if self.folding and self.switch_chain(node):
                return
            self.expr(node.cond)
            self.emit(wasm.IF + bytes([wasm.VOID]))
            self.block(node.then)
            if node.other is not None:
                self.emit(wasm.ELSE)
                if isinstance(node.other, ast.If):
                    self.stmt(node.other)
                else:
                    self.block(node.other)
            self.emit(wasm.END)
            # 0.47: whatever a branch leaves in a name holds only on that path
            self.lits.clear()
        elif self.folding and isinstance(node, ast.While) and isinstance(node.cond, ast.IntLit) and node.cond.value == 0 \
                and not any(has_let(s) for s in node.body.stmts):
            pass  # a loop that never runs emits nothing, unless its body declares a local (0.33)
        elif isinstance(node, ast.While):
            # 0.52: a loop that zeroes a run of an array is one memory.fill
            if self.folding and self.fill_loop(node):
                return
            if self.folding and self.copy_loop(node):
                return
            # 0.67: a byte-array count is an i8x16 compare
            if self.folding and self.simd_byte_count(node):
                return
            if self.folding and self.simd_byte_sum(node):
                return
            if self.folding and self.simd_f64_elem(node):
                return
            if self.folding and self.simd_f64_stencil(node):
                return
            # 0.55: a sum over a stride-1 i32 array is an i32x4 reduction
            if self.folding and self.simd_loop(node):
                return
            # 0.34: an invariant expression in the body is computed once, before the loop
            hoists = self.hoist_find(node.body) if self.folding else []
            self.hoists = hoists
            for i, h in enumerate(hoists):
                self.hcur = i
                self.expr(h)
                self.emit(wasm.local_set(self.param_count + 2 + i))
            self.hcur = -1
            # 0.46: the counter's range inside the body, for the pointer proofs and the sign proofs
            self.iv_push_range(node)
            # 0.44: the pointers start at base + (c * x + k) * esize, computed before the loop
            plan = self.iv_plan(node) if self.folding else []
            # 0.48: the divisions and remainders in the body whose dividend cannot be negative
            if self.folding:
                self.sg_stmts(node.body.stmts, True)
                # 0.49: the accesses whose index range is proved, pointer or not
                self.rg_stmts(node.body.stmts, True)
            for e in plan:
                ty, index = self.resolve(e["x"])
                self.emit(wasm.local_get(index))
                self.emit(wasm.i32_const(e["c"]))
                self.emit(b"\x6c")                 # i32.mul
                for t in e["terms"]:
                    self.expr(t)
                    self.emit(wasm.I32_ADD)
                self.emit(wasm.i32_const(4 if e["ty"] == "i32" else 8))
                self.emit(b"\x6c")                 # i32.mul
                self.emit(wasm.i32_const(e["base"]))
                self.emit(wasm.I32_ADD)
                self.emit(wasm.local_set(e["slot"]))
            for e in plan:
                if e.get("stepslot") is not None:
                    # 0.61: the step in bytes, once, before the loop
                    _, vi = self.resolve(self.iv_stepvar)
                    self.emit(wasm.local_get(vi))
                    self.emit(wasm.i32_const(e["esize"]))
                    self.emit(b"\x6c")             # i32.mul
                    self.emit(wasm.local_set(e["stepslot"]))
            self.emit(wasm.BLOCK + bytes([wasm.VOID]))
            self.emit(wasm.LOOP + bytes([wasm.VOID]))
            # 0.51: an integer comparison is inverted instead of emitting i32.eqz, one instruction
            # fewer per iteration. A float comparison keeps the eqz, because `lt` then `eqz` is not `ge`
            # when a NaN is involved.
            inv = {("<", "i32"): b"\x4e", ("<", "i64"): b"\x59",
                   (">", "i32"): b"\x4c", (">", "i64"): b"\x57",
                   ("<=", "i32"): b"\x4a", ("<=", "i64"): b"\x55",
                   (">=", "i32"): b"\x48", (">=", "i64"): b"\x53",
                   ("==", "i32"): b"\x47", ("==", "i64"): b"\x52",
                   ("!=", "i32"): b"\x46", ("!=", "i64"): b"\x51"}
            c = node.cond
            # the inversion is an optimisation like the rest, so seed mode leaves the eqz in place
            op = inv.get((getattr(c, "op", None), getattr(getattr(c, "left", None), "ty", None))) \
                if self.folding and isinstance(c, ast.Binary) else None
            if op is not None:
                self.expr(c.left)
                self.expr(c.right)
                self.emit(op)
            else:
                self.expr(node.cond)
                self.emit(wasm.I32_EQZ)
            self.emit(wasm.br_if(1))
            if self.folding:
                self.prove(node)
            self.block(node.body)
            # the pointer advances at the end of the body, before the branch back
            for e in plan:
                self.emit(wasm.local_get(e["slot"]))
                if e.get("stepslot") is not None:
                    self.emit(wasm.local_get(e["stepslot"]))
                else:
                    self.emit(wasm.i32_const(e["step"]))
                self.emit(wasm.I32_ADD)
                self.emit(wasm.local_set(e["slot"]))
            self.emit(wasm.br(0))
            self.emit(wasm.END)
            self.emit(wasm.END)
            self.ivstack.pop()
            self.lits.clear()
        elif isinstance(node, ast.ExprStmt):
            self.expr(node.value)
            if getattr(node.value, "pair_drop", False):
                self.emit(wasm.DROP)
                self.emit(wasm.DROP)
            elif getattr(node.value, "ty", None) not in (None, "void"):
                self.emit(wasm.DROP)
        elif isinstance(node, ast.Block):
            self.block(node)
        else:
            raise NotImplementedError(type(node).__name__)

    def fold(self, node, d=0):
        if not self.folding:
            return None
        """Constant folding, the same rules as cf in compiler/src/05_emit.dw: integer literals, unary - and !, binary
        operators other than && and ||; never a division or remainder that traps; depth past 40 is not folded."""
        def wrap(ty, v):
            if ty == "i32":
                v &= 0xFFFFFFFF
                return v - (1 << 32) if v >> 31 else v
            v &= 0xFFFFFFFFFFFFFFFF
            return v - (1 << 64) if v >> 63 else v
        if isinstance(node, ast.IntLit):
            return wrap(node.ty, node.value) if node.ty in ("i32", "i64") else None
        if d > 40:
            return None
        if isinstance(node, ast.Unary):
            if node.ty not in ("i32", "i64"):
                return None
            v = self.fold(node.value, d + 1)
            if v is None:
                return None
            if node.op == "!":
                return 1 if v == 0 else 0
            return wrap(node.ty, -v)
        if isinstance(node, ast.Binary):
            if node.op in ("&&", "||"):
                return None
            ty = node.left.ty
            if ty not in ("i32", "i64"):
                return None
            a = self.fold(node.left, d + 1)
            if a is None:
                return None
            b = self.fold(node.right, d + 1)
            if b is None:
                return None
            a, b = wrap(ty, a), wrap(ty, b)
            cmp = {"==": a == b, "!=": a != b, "<": a < b, ">": a > b, "<=": a <= b, ">=": a >= b}
            if node.op in cmp:
                return 1 if cmp[node.op] else 0
            if node.op == "+": return wrap(ty, a + b)
            if node.op == "-": return wrap(ty, a - b)
            if node.op == "*": return wrap(ty, a * b)
            if b == 0 or (b == -1 and a == -(1 << (31 if ty == "i32" else 63))):
                return None
            q = abs(a) // abs(b)
            if (a < 0) != (b < 0):
                q = -q
            if node.op == "/": return wrap(ty, q)
            if node.op == "%": return wrap(ty, a - q * b)
        return None

    # 0.34: loop-invariant code motion, the same rules and the same choices as hoist_find,
    # hoist_ok, hoist_scan and body_assigns in compiler/src/05_emit.dw
    def body_assigns(self, stmts, name):
        stack = list(reversed(stmts))
        while stack:
            s = stack.pop()
            if isinstance(s, (ast.Let, ast.Assign)) and s.name == name:
                return True
            if isinstance(s, ast.Block):
                stack.extend(reversed(s.stmts))
            elif isinstance(s, ast.If):
                stack.extend(reversed(s.then.stmts))
                if s.other is not None:
                    stack.append(s.other)
            elif isinstance(s, ast.While):
                stack.extend(reversed(s.body.stmts))
        return False

    def hoist_ok(self, node, body, d=0):
        """the node count when this expression may move out of the loop, 0 when it may not"""
        if d > 64 or getattr(node, "ty", None) != "i32":
            return 0
        if isinstance(node, (ast.IntLit, ast.BoolLit)):
            return 1
        if isinstance(node, ast.Var):
            try:
                ty, index = self.resolve(node.name)
            except KeyError:
                # a local declared in a block inside the loop: its scope is not open yet, and the
                # loop body declares it, so it is never invariant (the D compiler reaches the same
                # answer through body_assigns)
                return 0
            if isinstance(index, tuple):
                return 0  # a global, which a call in the body can change
            return 0 if self.body_assigns(body.stmts, node.name) else 1
        if isinstance(node, ast.Unary):
            c = self.hoist_ok(node.value, body, d + 1)
            return 0 if c == 0 else c + 1
        if isinstance(node, ast.Binary):
            if node.op in ("/", "%"):
                return 0  # it can trap, and the loop may run zero times
            a = self.hoist_ok(node.left, body, d + 1)
            if a == 0:
                return 0
            b = self.hoist_ok(node.right, body, d + 1)
            return 0 if b == 0 else a + b + 1
        return 0

    def hoist_hasvar(self, node, d=0):
        if d > 64:
            return False
        if isinstance(node, ast.Var):
            return True
        if isinstance(node, ast.Unary):
            return self.hoist_hasvar(node.value, d + 1)
        if isinstance(node, ast.Binary):
            return self.hoist_hasvar(node.left, d + 1) or self.hoist_hasvar(node.right, d + 1)
        return False

    def hoist_collect(self, node, body, out, d=0):
        """the hoistable parts of one expression, in source order: a node that may move is taken and its
        children are not searched, so a hoisted node never contains another one; three at most"""
        if d > 64 or len(out) >= 3:
            return
        # at least three nodes, so a bare name or a literal never gets a temporary of its own
        if self.hoist_ok(node, body, 0) > 2:
            if self.hoist_hasvar(node):
                out.append(node)
                return
        if isinstance(node, ast.Unary):
            self.hoist_collect(node.value, body, out, d + 1)
        elif isinstance(node, ast.Binary):
            self.hoist_collect(node.left, body, out, d + 1)
            self.hoist_collect(node.right, body, out, d + 1)

    def hoist_find(self, block):
        out = []
        stack = list(block.stmts)
        while stack and len(out) < 3:
            s = stack.pop()
            if isinstance(s, (ast.Let, ast.Assign, ast.Print, ast.ExprStmt)):
                self.hoist_collect(s.value, block, out)
            if isinstance(s, ast.Block):
                stack.extend(s.stmts)
            elif isinstance(s, ast.If):
                stack.extend(s.then.stmts)
                if s.other is not None:
                    stack.append(s.other)
        return out

    def expr(self, node):
        for i, h in enumerate(self.hoists):
            if node is h and i != self.hcur:
                self.emit(wasm.local_get(self.param_count + 2 + i))
                return
        if isinstance(node, (ast.Unary, ast.Binary)):
            v = self.fold(node)
            if v is not None:
                self.emit(wasm.i32_const(v) if node.ty == "i32" else wasm.i64_const(v))
                return
        if (self.folding and isinstance(node, ast.Binary) and node.op in ("==", "!=")
                and isinstance(node.left, ast.Binary) and node.left.op == "%"
                and node.left.left.ty in ("i32", "i64")
                and not isinstance(node.left.left, (ast.IntLit, ast.FloatLit, ast.BoolLit))):
            # 0.42: `(x % 2^k) == 0` is `(x & (2^k-1)) == 0`, and the same for !=. The two agree on being zero for
            # every x including negative ones, because x % 2^k is zero exactly when the low k bits of x are zero, so
            # the sign of the remainder does not matter here. As em_remtest in compiler/src/05_emit.dw.
            zero = self.fold(node.right)
            c = self.fold(node.left.right)
            ty = node.left.left.ty
            bits = 32 if ty == "i32" else 64
            if zero == 0 and c is not None and c >= 2 and c & (c - 1) == 0 and 0 < c.bit_length() - 1 <= 30:
                self.expr(node.left.left)
                self.emit(wasm.i32_const(c - 1) if ty == "i32" else wasm.i64_const(c - 1))
                self.emit(wasm.I32_AND if ty == "i32" else wasm.I64_AND)
                self.emit(wasm.I32_EQZ if ty == "i32" else wasm.I64_EQZ)
                if node.op == "!=":
                    self.emit(wasm.I32_EQZ)
                return
        if (isinstance(node, ast.Binary) and node.op in ("/", "%") and node.left.ty in ("i32", "i64")
                and not isinstance(node.left, (ast.IntLit, ast.FloatLit, ast.BoolLit))):
            # strength reduction (0.24; any dividend from 0.28), as em_pow2 in compiler/src/05_emit.dw: signed x / 2^k and
            # x % 2^k with shifts. A variable is read directly; any other dividend is evaluated once into the temporary
            # local (local.tee) and read back from it, so `(a + b) / 2` is reduced too.
            c = self.fold(node.right)
            bits = 32 if node.left.ty == "i32" else 64
            if c is not None and c >= 2 and c & (c - 1) == 0 and c.bit_length() - 1 < bits - 1:
                k = c.bit_length() - 1
                ty = node.left.ty
                cst = (lambda v: wasm.i32_const(v)) if ty == "i32" else (lambda v: wasm.i64_const(v))
                if getattr(node, "_nonneg", False) or getattr(node, "_even", False):
                    # 0.48: a dividend that cannot be negative needs no sign fixup
                    # 0.50: an even dividend can be negative, so its shift is arithmetic
                    self.expr(node.left)
                    if node.op == "%":
                        self.emit(cst(c - 1))
                        self.emit(wasm.I32_AND if ty == "i32" else wasm.I64_AND)
                    elif getattr(node, "_nonneg", False):
                        self.emit(cst(k))
                        self.emit(b"\x76" if ty == "i32" else b"\x88")   # i32.shr_u / i64.shr_u
                    else:
                        self.emit(cst(k))
                        self.emit(b"\x75" if ty == "i32" else b"\x87")   # i32.shr_s / i64.shr_s
                    return
                shl, shrs, shru, add, sub = (0x74, 0x75, 0x76, 0x6A, 0x6B) if ty == "i32" else (0x86, 0x87, 0x88, 0x7C, 0x7D)
                # the dividend is read twice for a division and three times for a remainder
                isvar = isinstance(node.left, ast.Var) or not self.folding  # no temporary local without folding
                tmp = self.param_count + (1 if ty == "i64" else 0)
                self.expr(node.left)
                if isvar:
                    self.expr(node.left)
                else:
                    self.tee(tmp)  # local.tee, the temporary
                    self.emit(wasm.local_get(tmp))
                if node.op == "%":
                    if isvar:
                        self.expr(node.left)
                    else:
                        self.emit(wasm.local_get(tmp))
                self.emit(cst(bits - 1)); self.emit(bytes([shrs])); self.emit(cst(bits - k)); self.emit(bytes([shru])); self.emit(bytes([add]))
                self.emit(cst(k)); self.emit(bytes([shrs]))
                if node.op == "%":
                    self.emit(cst(k)); self.emit(bytes([shl])); self.emit(bytes([sub]))
                return
        if (isinstance(node, ast.Binary) and node.op in ("/", "%") and node.left.ty == "i32"
                and not isinstance(node.left, (ast.IntLit, ast.FloatLit, ast.BoolLit))):
            # 0.59: a division or remainder by a constant that is not a power of two is the magic multiply,
            # as em_divconst in compiler/src/05_emit.dw
            c = self.fold(node.right)
            if c is not None and 2 <= abs(c) <= 2147483647:
                dm = abs(c)
                m, s = magic_div(dm)
                isvar = isinstance(node.left, ast.Var) or not self.folding  # no temporary local without folding
                tmp = self.param_count
                nonneg = self.folding and getattr(node, "_nonneg", False)
                # 0.60: a name and a divisor share one quotient inside a statement
                qvar = None
                if self.folding and isinstance(node.left, ast.Var):
                    _, idx = self.resolve(node.left.name)
                    qvar = idx if isinstance(idx, int) else None
                reuse = qvar is not None and self.dv == (1, qvar, c)
                rec = False
                if not reuse:
                    self.dv = (0, 0, 0)
                    if qvar is not None:
                        self.dv = (1, qvar, c)
                        rec = True

                def dx():
                    if isvar:
                        self.expr(node.left)
                    else:
                        self.emit(wasm.local_get(tmp))

                if reuse:
                    if node.op == "%":
                        self.expr(node.left)
                        self.emit(wasm.local_get(tmp))
                        self.emit(wasm.i32_const(dm))
                        self.emit(b"\x6c"); self.emit(b"\x6b")     # x - q * dm
                    else:
                        if c < 0:
                            self.emit(wasm.i32_const(0))
                        self.emit(wasm.local_get(tmp))
                        if c < 0:
                            self.emit(b"\x6b")                     # 0 - q
                    return
                if c < 0 and node.op == "/":
                    self.emit(wasm.i32_const(0))
                self.expr(node.left)
                if not isvar:
                    self.emit(b"\x22" + wasm.uleb(tmp))  # local.tee, the temporary
                if node.op == "%":
                    dx()  # the dividend that stays under the quotient
                self.emit(b"\xac")                      # i64.extend_i32_s
                self.emit(wasm.i64_const(m))
                self.emit(b"\x7e")                      # i64.mul
                self.emit(wasm.i64_const(32))
                self.emit(b"\x87")                      # i64.shr_s
                self.emit(b"\xa7")                      # i32.wrap_i64
                if m < 0:
                    dx(); self.emit(b"\x6a")            # i32.add, the magic number is negative
                if s > 0:
                    self.emit(wasm.i32_const(s)); self.emit(b"\x75")   # i32.shr_s
                if not nonneg:
                    dx(); self.emit(wasm.i32_const(31)); self.emit(b"\x75"); self.emit(b"\x6b")  # q -= x >> 31
                if rec:
                    self.tee(tmp, keep=True)
                if node.op == "%":
                    self.emit(wasm.i32_const(dm)); self.emit(b"\x6c"); self.emit(b"\x6b")       # x - q * dm
                if c < 0 and node.op == "/":
                    self.emit(b"\x6b")                  # 0 - q
                return
        if isinstance(node, ast.IntLit):
            self.emit(wasm.i32_const(node.value) if node.ty == "i32" else wasm.i64_const(node.value))
        elif isinstance(node, ast.FloatLit):
            self.emit(wasm.f64_const(node.value))
        elif isinstance(node, ast.BoolLit):
            self.emit(wasm.i32_const(1 if node.value else 0))
        elif isinstance(node, ast.Index):
            ty = self.array_address(node)
            if ty == "i32":
                self.emit(b"\x28\x02\x00")
            elif ty == "i8":
                self.emit(b"\x2c\x00\x00")
            elif ty == "u8":
                self.emit(b"\x2d\x00\x00")
            else:
                self.emit(b"\x2b\x03\x00" if ty == "f64" else b"\x29\x03\x00")
        elif isinstance(node, ast.Var):
            ty, index = self.resolve(node.name)
            self.emit(wasm.global_get(index[1]) if isinstance(index, tuple) else wasm.local_get(index))
        elif isinstance(node, ast.Cast):
            self.expr(node.value)
            opcode = CONVERT.get((node.value.ty, node.type))
            if opcode:
                self.emit(opcode)
        elif isinstance(node, ast.Unary):
            if node.op == "!":
                self.expr(node.value)
                self.emit(wasm.I32_EQZ)
            elif node.ty == "f64":
                self.expr(node.value)
                self.emit(b"\x9a")  # f64.neg
            else:
                self.emit(wasm.i32_const(0) if node.ty == "i32" else wasm.i64_const(0))
                self.expr(node.value)
                self.emit(wasm.I32_SUB if node.ty == "i32" else wasm.I64_SUB)
        elif isinstance(node, ast.Binary):
            # 0.30: && and || are booleans (0 or 1), not the right operand's value. Folding off keeps the
            # old code, because the 0.5.0 seed was built with it.
            if node.op == "&&":
                self.expr(node.left)
                self.emit(wasm.IF + bytes([wasm.I32]))
                self.expr(node.right)
                if self.folding:
                    self.emit(wasm.i32_const(0)); self.emit(wasm.I32_NE)
                self.emit(wasm.ELSE)
                self.emit(wasm.i32_const(0))
                self.emit(wasm.END)
                return
            if node.op == "||":
                self.expr(node.left)
                self.emit(wasm.IF + bytes([wasm.I32]))
                self.emit(wasm.i32_const(1))
                self.emit(wasm.ELSE)
                self.expr(node.right)
                if self.folding:
                    self.emit(wasm.i32_const(0)); self.emit(wasm.I32_NE)
                self.emit(wasm.END)
                return
            # 0.36: the same pure expression on both sides is computed once, into its temporary;
            # 0.41: an i64 node uses the i64 temporary, the same one the strength reduction uses
            if self.folding and node.left.ty in ("i32", "i64") and node.op not in ("/", "%") \
                    and cse_nodes(node.left) >= 3 and cse_pure(node.left) and cse_eq(node.left, node.right):
                tmp = self.param_count + (1 if node.left.ty == "i64" else 0)
                self.expr(node.left)
                self.tee(tmp)  # local.tee, the temporary
                self.emit(wasm.local_get(tmp))
                self.emit(BINOP.get((node.left.ty, node.op)))
                return
            self.expr(node.left)
            self.expr(node.right)
            opcode = BINOP.get((node.left.ty, node.op))
            if opcode is None:
                raise NotImplementedError("no opcode for %s %s" % (node.left.ty, node.op))
            self.emit(opcode)
        elif isinstance(node, ast.Call):
            for arg in node.args:
                self.expr(arg)
            if node.name == "lexit":
                # the import's index, found by name so it does not depend on how many imports precede it
                self.emit(wasm.i32_const(1))
                self.emit(wasm.call(self.module.proc_exit))
            elif node.name == "read_in":
                self.emit(wasm.call(self.module.helpers["write_bytes"] + 3))
            elif node.name == "write_out":
                self.emit(wasm.call(self.module.helpers["write_bytes"]))
            elif node.name in INTRINSIC_BYTES:
                self.emit(INTRINSIC_BYTES[node.name])
            else:
                self.emit(wasm.call(self.module.user[ node.name ]))
        else:
            raise NotImplementedError(type(node).__name__)


# ---------------------------------------------------------------- compile-time evaluation (0.62)
# A call to a function that returns one i32 or i64, with every argument a constant, is evaluated
# here and the call becomes the literal it returns. This is folding, not codegen: the program that
# runs is shorter and the function is no longer called at all.
#
# The rules, the same as ce_step, ce_expr, ce_stmt and ce_call in compiler/src/04_check.dw:
#   value types  i32 and i64 only; a float anywhere refuses.
#   statements   block, let, assign, if, while, return, expression statement. A print, an array read
#                or write, a two-result let or return refuses.
#   expressions  literals, names that are locals of the function being evaluated, unary - and !,
#                every binary operator, a cast between i32 and i64, the five i32 bit built-ins, and
#                a call that is itself evaluable. A global, a struct field, a host import or an
#                unknown name refuses.
#   traps        a division by zero or the minimum value divided by -1 refuses, so the call stays in
#                the program and traps where it always did.
#   budget       one step per statement and per expression node plus one per loop iteration, 1,000,000
#                steps, 64 nested calls and 200 nested nodes per call site, so the compiler cannot
#                hang on a call that would not finish.
CE_MAXSTEPS = 1000000
CE_MAXDEPTH = 64
CE_MAXEXPR = 200


class _CeFail(Exception):
    """the call cannot be evaluated at compile time"""


class _Ceval(Interpreter):
    """One call, evaluated at compile time. The semantics are the interpreter's, which is the oracle
    the other gates check the compiler against; what differs is that anything with an effect, any
    memory access, any float, any host import and any global refuses instead of running."""

    def __init__(self, program):
        Interpreter.__init__(self, program)
        self.globals = {}
        self.steps = 0
        self.depth = 0
        self.exdepth = 0

    def tick(self):
        self.steps += 1
        if self.steps > CE_MAXSTEPS:
            raise _CeFail

    def call(self, fn, args):
        self.depth += 1
        try:
            if self.depth > CE_MAXDEPTH:
                raise _CeFail
            return Interpreter.call(self, fn, args)
        finally:
            self.depth -= 1

    def stmt(self, node, frame):
        if isinstance(node, (ast.Print, ast.IndexAssign)):
            raise _CeFail
        if isinstance(node, ast.Let) and node.name2 is not None:
            raise _CeFail
        if isinstance(node, ast.Return) and node.value2 is not None:
            raise _CeFail
        self.exdepth += 1
        try:
            if self.exdepth > CE_MAXEXPR:
                raise _CeFail
            return Interpreter.stmt(self, node, frame)
        finally:
            self.exdepth -= 1

    def eval(self, node, frame):
        if isinstance(node, (ast.Index, ast.FloatLit)):
            raise _CeFail
        if getattr(node, "ty", None) == "f64":
            raise _CeFail
        if isinstance(node, ast.Cast) and node.type == "f64":
            raise _CeFail
        if isinstance(node, ast.Call) and node.name not in BITOPS:
            fn = self.functions.get(node.name)
            if fn is None or fn.imported or fn.ret2 is not None:
                raise _CeFail
        self.exdepth += 1
        try:
            if self.exdepth > CE_MAXEXPR:
                raise _CeFail
            return Interpreter.eval(self, node, frame)
        finally:
            self.exdepth -= 1

    def try_call(self, call):
        """the value the call returns, or None when it cannot be evaluated"""
        fn = self.functions.get(call.name)
        if fn is None or fn.imported:
            return None
        if fn.ret not in ("i32", "i64") or fn.ret2 is not None:
            return None
        if len(call.args) != len(fn.params):
            return None
        for param, arg in zip(fn.params, call.args):
            if param.type not in ("i32", "i64") or getattr(arg, "ty", None) != param.type:
                return None
        self.steps = 0
        self.depth = 0
        self.exdepth = 0
        self.output = []
        try:
            args = [self.eval(arg, Frame(fn, {})) for arg in call.args]
            value = self.call(fn, args)
        except (_CeFail, Trap, KeyError, NotImplementedError, RecursionError):
            return None
        if value is None:
            return None
        return value


def _ce_lit(node, value):
    out = ast.IntLit(node.line, node.col, value)
    out.ty = "i32" if -(1 << 31) <= value < (1 << 31) else "i64"
    return out


def _ce_walk_expr(node, ev, d):
    """fold every call under this expression, bottom up, and answer the node to keep in its place"""
    if node is None or d > CE_MAXEXPR:
        return node
    if isinstance(node, ast.Call):
        node.args = [_ce_walk_expr(a, ev, d + 1) for a in node.args]
        value = ev.try_call(node)
        if value is None:
            return node
        lit = _ce_lit(node, value)
        lit.ty = node.ty
        return lit
    if isinstance(node, (ast.Unary, ast.Cast)):
        node.value = _ce_walk_expr(node.value, ev, d + 1)
        return node
    if isinstance(node, ast.Binary):
        node.left = _ce_walk_expr(node.left, ev, d + 1)
        node.right = _ce_walk_expr(node.right, ev, d + 1)
        return node
    if isinstance(node, ast.Index):
        node.index = _ce_walk_expr(node.index, ev, d + 1)
        return node
    return node


def _ce_walk_stmts(stmts, ev, d):
    for st in stmts:
        if isinstance(st, (ast.Let, ast.Assign, ast.Print, ast.ExprStmt)):
            st.value = _ce_walk_expr(st.value, ev, d + 1)
        elif isinstance(st, ast.Return):
            if st.value is not None:
                st.value = _ce_walk_expr(st.value, ev, d + 1)
            if st.value2 is not None:
                st.value2 = _ce_walk_expr(st.value2, ev, d + 1)
        elif isinstance(st, ast.IndexAssign):
            st.index = _ce_walk_expr(st.index, ev, d + 1)
            st.value = _ce_walk_expr(st.value, ev, d + 1)
        elif isinstance(st, ast.If):
            st.cond = _ce_walk_expr(st.cond, ev, d + 1)
            _ce_walk_stmts(st.then.stmts, ev, d + 1)
            if st.other is not None:
                if isinstance(st.other, ast.If):
                    _ce_walk_stmts([st.other], ev, d + 1)
                else:
                    _ce_walk_stmts(st.other.stmts, ev, d + 1)
        elif isinstance(st, ast.While):
            st.cond = _ce_walk_expr(st.cond, ev, d + 1)
            _ce_walk_stmts(st.body.stmts, ev, d + 1)
        elif isinstance(st, ast.Block):
            _ce_walk_stmts(st.stmts, ev, d + 1)


def ceval_program(program):
    """replace the calls that can be evaluated at compile time by the literal they return"""
    ev = _Ceval(program)
    for fn in program.functions:
        if not fn.imported:
            _ce_walk_stmts(fn.body.stmts, ev, 0)


# ---------------------------------------------------------------- inlining (0.35)
# The same rules and the same choice as inl_ok, inl_shape, inl_uses, inl_copy and inl_subst in
# compiler/src/04_check.dw: a function whose body is exactly `return <expr>;`, where the expression
# holds no call and reads every parameter at most once, is replaced at a call site by a copy of that
# expression with the arguments substituted for the parameters. Every argument must be a literal or a
# name. The callee keeps its own function. Off when folding is off, so the 0.5.0 seed is reproduced.
INL_MAXNODES = 24
INL_MAXDEPTH = 8


def inl_shape(node, d=0):
    """the node count when the expression may be inlined, 0 when it may not"""
    if node is None or d > INL_MAXDEPTH:
        return 0
    if isinstance(node, (ast.IntLit, ast.BoolLit, ast.FloatLit, ast.Var)):
        return 1
    if isinstance(node, (ast.Unary, ast.Cast)):
        c = inl_shape(node.value, d + 1)
        return 0 if c == 0 else c + 1
    if isinstance(node, ast.Binary):
        a = inl_shape(node.left, d + 1)
        if a == 0:
            return 0
        b = inl_shape(node.right, d + 1)
        return 0 if b == 0 else a + b + 1
    return 0


def inl_uses(node, name, d=0):
    if node is None or d > INL_MAXDEPTH:
        return 0
    if isinstance(node, ast.Var):
        return 1 if node.name == name else 0
    if isinstance(node, (ast.Unary, ast.Cast)):
        return inl_uses(node.value, name, d + 1)
    if isinstance(node, ast.Binary):
        return inl_uses(node.left, name, d + 1) + inl_uses(node.right, name, d + 1)
    return 0


def inl_subst(node, args, params, d=0):
    """a copy of the expression with each parameter read replaced by a copy of its argument.
    The copy keeps the type the checker gave the original, which the emitter reads."""
    if isinstance(node, ast.Var) and node.name in params:
        return copy.deepcopy(args[params.index(node.name)])
    if isinstance(node, ast.Unary):
        out = ast.Unary(node.line, node.col, node.op, inl_subst(node.value, args, params, d + 1))
    elif isinstance(node, ast.Cast):
        out = ast.Cast(node.line, node.col, node.type, inl_subst(node.value, args, params, d + 1))
    elif isinstance(node, ast.Binary):
        out = ast.Binary(node.line, node.col, node.op,
                         inl_subst(node.left, args, params, d + 1),
                         inl_subst(node.right, args, params, d + 1))
    else:
        return copy.deepcopy(node)
    if getattr(node, "ty", None) is not None:
        out.ty = node.ty
    return out


def inl_expr(node, table, d=0):
    """rewrite in place the calls in one expression; returns the node to use in its place"""
    if node is None or d > 64:
        return node
    if isinstance(node, ast.Call):
        fn = table.get(node.name)
        if fn is not None and fn["ok"](node):
            return fn["subst"](node)
        node.args = [inl_expr(a, table, d + 1) for a in node.args]
        return node
    if isinstance(node, ast.Binary):
        node.left = inl_expr(node.left, table, d + 1)
        node.right = inl_expr(node.right, table, d + 1)
        return node
    if isinstance(node, (ast.Unary, ast.Cast)):
        node.value = inl_expr(node.value, table, d + 1)
        return node
    if isinstance(node, ast.Index):
        node.index = inl_expr(node.index, table, d + 1)
        return node
    return node


def inl_stmts(stmts, table, d=0):
    if d > 64:
        return
    for s in stmts:
        if isinstance(s, (ast.Let, ast.Assign, ast.Print, ast.Return, ast.ExprStmt)):
            if s.value is not None:
                s.value = inl_expr(s.value, table, 0)
        elif isinstance(s, ast.IndexAssign):
            s.index = inl_expr(s.index, table, 0)
            s.value = inl_expr(s.value, table, 0)
        elif isinstance(s, ast.Block):
            inl_stmts(s.stmts, table, d + 1)
        elif isinstance(s, ast.If):
            s.cond = inl_expr(s.cond, table, 0)
            inl_stmts(s.then.stmts, table, d + 1)
            if s.other is not None:
                if isinstance(s.other, ast.If):
                    inl_stmts([s.other], table, d + 1)
                else:
                    inl_stmts(s.other.stmts, table, d + 1)
        elif isinstance(s, ast.While):
            s.cond = inl_expr(s.cond, table, 0)
            inl_stmts(s.body.stmts, table, d + 1)


def inline_program(program):
    """replace the calls that can be inlined, in every function"""
    table = {}
    for fn in program.functions:
        if fn.imported or fn.ret is None or getattr(fn, "ret2", None) is not None:
            continue  # 0.57: a function that returns two values is never inlined
        body = fn.body.stmts
        if len(body) != 1 or not isinstance(body[0], ast.Return) or body[0].value is None:
            continue
        expr = body[0].value
        n = inl_shape(expr)
        if n == 0 or n > INL_MAXNODES:
            continue
        params = [p.name for p in fn.params]
        if any(inl_uses(expr, name) > 1 for name in params):
            continue

        def ok(call, expr=expr, params=params):
            if len(call.args) != len(params):
                return False
            if not all(isinstance(a, (ast.IntLit, ast.BoolLit, ast.FloatLit, ast.Var)) for a in call.args):
                return False
            return True

        def subst(call, expr=expr, params=params):
            return inl_subst(expr, call.args, params)

        table[fn.name] = {"ok": ok, "subst": subst}
    if not table:
        return
    for fn in program.functions:
        if not fn.imported:
            inl_stmts(fn.body.stmts, table)


# ---------------------------------------------------------------- common subexpressions (0.36)
# The same rules as cse_pure, cse_nodes and cse_eq in compiler/src/05_emit.dw: two sides of a binary
# node that are the same expression, built only from names and literals and operators that cannot
# trap, are evaluated once into the i32 temporary local and the second side reads it back.
def cse_pure(node, d=0):
    if node is None or d > 64:
        return False
    if isinstance(node, (ast.IntLit, ast.BoolLit, ast.Var)):
        return True
    if isinstance(node, ast.Unary):
        return cse_pure(node.value, d + 1)
    if isinstance(node, ast.Binary):
        if node.op in ("/", "%"):
            return False
        return cse_pure(node.left, d + 1) and cse_pure(node.right, d + 1)
    return False


def cse_nodes(node, d=0):
    if node is None or d > 64:
        return 0
    if isinstance(node, ast.Unary):
        return cse_nodes(node.value, d + 1) + 1
    if isinstance(node, ast.Binary):
        return cse_nodes(node.left, d + 1) + cse_nodes(node.right, d + 1) + 1
    return 1


def cse_eq(a, b, d=0):
    if a is None or b is None or d > 64:
        return False
    if type(a) is not type(b):
        return False
    if isinstance(a, (ast.IntLit, ast.BoolLit, ast.FloatLit)):
        return a.value == b.value
    if isinstance(a, ast.Var):
        return a.name == b.name
    if isinstance(a, ast.Unary):
        return a.op == b.op and cse_eq(a.value, b.value, d + 1)
    if isinstance(a, ast.Binary):
        return a.op == b.op and cse_eq(a.left, b.left, d + 1) and cse_eq(a.right, b.right, d + 1)
    return False


def _xv_reads(node, name, d=0):
    """does the expression read this local? an entry dies when a statement assigns a local it reads, not
    only when it assigns the local the value was stored in"""
    if node is None or d > 200:
        return False
    if isinstance(node, ast.Var):
        return node.name == name
    if isinstance(node, ast.Unary):
        return _xv_reads(node.value, name, d + 1)
    if isinstance(node, ast.Binary):
        return _xv_reads(node.left, name, d + 1) or _xv_reads(node.right, name, d + 1)
    return False


def _xv_hascall(node, d=0):
    """a call can change a global the expression reads, so it clears the table"""
    if node is None or d > 200:
        return False
    if isinstance(node, ast.Call):
        return True
    if isinstance(node, ast.Unary):
        return _xv_hascall(node.value, d + 1)
    if isinstance(node, ast.Binary):
        return _xv_hascall(node.left, d + 1) or _xv_hascall(node.right, d + 1)
    return False


XV_MAX = 4


def _cse_blocks(stmts):
    """0.39: a value a statement has just put in a local is read back from that local instead of computed
    again. The table is a list of (expression, name). An entry dies when a statement assigns a local the
    expression reads, and a nested block, if or while clears the table, because a local it assigns may or
    may not have been assigned."""
    table = []

    def find(node):
        for expr, name in table:
            if cse_eq(expr, node):
                return name
        return None

    def walk(node):
        if node is None:
            return None
        if isinstance(node, (ast.Binary, ast.Unary)):
            name = find(node)
            if name is not None:
                v = ast.Var(line=node.line, col=node.col, name=name)
                # the checker annotates nodes with their type; the read keeps the same type
                if hasattr(node, "ty"):
                    v.ty = node.ty
                return v
        if isinstance(node, ast.Unary):
            node.value = walk(node.value)
        elif isinstance(node, ast.Binary):
            node.left = walk(node.left)
            node.right = walk(node.right)
        return node

    def drop(name):
        for i in range(len(table) - 1, -1, -1):
            expr, slot = table[i]
            if slot == name or _xv_reads(expr, name):
                del table[i]

    for st in stmts:
        e = None
        slot = None
        if isinstance(st, (ast.Let, ast.Assign)):
            e = st.value
            slot = st.name
        elif isinstance(st, (ast.Print, ast.Return, ast.ExprStmt)):
            e = getattr(st, "value", None)
        if e is not None:
            new = walk(e)
            if new is not e:
                st.value = new
            e = new
        if slot is not None:
            drop(slot)
        if e is not None and _xv_hascall(e):
            table.clear()
        if (e is not None and slot is not None and len(table) < XV_MAX
                and cse_pure(e) and isinstance(e, (ast.Binary, ast.Unary))):
            table.append((e, slot))
        if isinstance(st, ast.Block):
            _cse_blocks(st.stmts)
            table.clear()
        elif isinstance(st, (ast.If, ast.While, ast.IndexAssign)):
            table.clear()


def cse_blocks_program(program):
    for fn in program.functions:
        if fn.imported or fn.body is None:
            continue
        _cse_blocks(fn.body.stmts)


def _calls_in(node, out):
    """every function name called anywhere under this node"""
    stack = [node]
    seen = 0
    while stack and seen < 200000:
        n = stack.pop()
        seen += 1
        if isinstance(n, (list, tuple)):
            stack.extend(n)
            continue
        if isinstance(n, ast.Call):
            out.add(n.name)
        fields = getattr(n, "__dict__", None)
        if fields:
            for v in fields.values():
                if isinstance(v, (ast.Node, list, tuple)):
                    stack.append(v)


def deadfn_program(program):
    """0.37: drop a function that no call, export or main reaches.

    Roots are main and every exported function; edges are the calls in a reachable body. An imported
    function is not a defined function and is left alone. This runs after inlining, so a helper that
    was inlined at its only call site is dropped here."""
    defined = [fn for fn in program.functions if not fn.imported]
    byname = {fn.name: fn for fn in defined}
    reach = set()
    stack = [fn for fn in defined if fn.name == "main" or fn.exported]
    while stack:
        fn = stack.pop()
        if fn.name in reach:
            continue
        reach.add(fn.name)
        called = set()
        _calls_in(fn.body, called)
        for name in called:
            if name in byname and name not in reach:
                stack.append(byname[name])
    program.functions = [fn for fn in program.functions if fn.imported or fn.name in reach]
    return len(defined) - len(reach)

class Generator:
    def __init__(self, folding=True):
        self.folding = folding
        self.helpers = {}
        self.user = {}

    def generate(self, program):
        module = wasm.Module(program.pages)
        module.amap = self.amap = {}
        cur = array_base(len(program.strdata))
        for aname, aty, asize, _l, _c in program.arrays:
            off = (cur + 7) // 8 * 8
            module.amap[aname] = (aty, asize, off)
            cur = off + asize * (4 if aty == "i32" else (1 if aty in ("i8", "u8") else 8))
        module.gmap = self.gmap = {}
        glist = []
        for i, (gname, gty, gval, _l, _c) in enumerate(program.globals):
            module.gmap[gname] = (gty, i)
            glist.append((gty, gval))
        module.globals = glist
        module.add_data(NEWLINE_OFFSET, b"\n")
        if program.strdata:
            module.add_data(256, program.strdata)
        uses_read = getattr(program, "uses_read", False)

        t_fd_write = module.add_type(["i32", "i32", "i32", "i32"], ["i32"])
        t_write = module.add_type(["i32", "i32"], [])
        t_print_i64 = module.add_type(["i64"], [])
        t_print_i32 = module.add_type(["i32"], [])

        fd_write = module.add_import("wasi_snapshot_preview1", "fd_write", t_fd_write)
        if uses_read:
            t_read = module.add_type(["i32", "i32"], ["i32"])
            fd_read = module.add_import("wasi_snapshot_preview1", "fd_read", t_fd_write)
        # 0.64: proc_exit comes after fd_read, so its index is 1 + uses_read and the helper call indexes
        # that follow the import count keep the offsets they had
        # the seed mode compiles the 0.5.0 source, which predates this import, and its module has to stay
        # byte for byte the Rust-built seed
        proc_exit = module.add_import("wasi_snapshot_preview1", "proc_exit", t_print_i32) if self.folding else None
        self.proc_exit = module.proc_exit = proc_exit
        # 0.27: the abounds helper is emitted only when some array access has a literal index
        # outside its array; every other access is checked inline, or needs no check
        # FOLD off is the 0.5.0 seed mode: the old rule, a helper whenever the source uses an array
        needs_bounds = program_needs_bounds(program, self.amap) if self.folding else getattr(program, "uses_arrays", False)
        if needs_bounds:
            t_ab = module.add_type(["i32", "i32"], ["i32"])
        # host imports: after the WASI ones, in source order; their types come before the types of the functions
        for fn in program.functions:
            if fn.imported:
                t = module.add_type([p.type for p in fn.params], fn_results(fn))
                self.user[fn.name] = module.add_import("env", fn.name, t)
        defined = [fn for fn in program.functions if not fn.imported]

        write_index = module.add_function(t_write, [], self._write_bytes(fd_write))
        print_i64_index = module.add_function(t_print_i64, [(1, "i32"), (1, "i32"), (1, "i64"), (1, "i64")],
                                              self._print_i64(write_index))
        print_i32_index = module.add_function(t_print_i32, [], self._print_i32(print_i64_index))
        self.helpers = {"write_bytes": write_index, "print_i64": print_i64_index, "print_i32": print_i32_index}

        # Reserve user function indices before emitting bodies, so calls resolve.
        if uses_read:
            module.add_function(t_read, [], self._read_in(fd_read))
        if needs_bounds:
            self.abounds = module.abounds = module.add_function(
                t_ab, [], b"\x20\x00\x20\x01\x4f\x04\x40\x00\x0b\x20\x00")
        start_index = write_index + 3 + (1 if uses_read else 0) + (1 if needs_bounds else 0)
        for offset, fn in enumerate(defined):
            self.user[fn.name] = start_index + offset

        emitters = []
        for fn in defined:
            params = [p.type for p in fn.params]
            results = fn_results(fn)
            type_index = module.add_type(params, results)
            emitter = FunctionEmitter(self, fn, self.user[fn.name], self.folding)
            groups, body = emitter.compile()
            emitters.append((type_index, groups, body))
        for type_index, groups, body in emitters:
            module.add_function(type_index, groups, body)

        main = next(fn for fn in program.functions if fn.name == "main")
        t_start = module.add_type([], [])
        start_body = bytearray()
        start_body += wasm.call(self.user["main"])
        if main.ret == "i32":
            start_body += wasm.DROP
        start = module.add_function(t_start, [], bytes(start_body))

        module.add_export("_start", 0x00, start)
        module.add_export("memory", 0x02, 0)
        for fn in defined:
            if fn.exported:
                module.add_export(fn.name, 0x00, self.user[fn.name])
        return module.encode()

    @staticmethod
    def _read_in(fd_read):
        out = bytearray()
        out += wasm.i32_const(IOVEC_OFFSET) + wasm.local_get(0) + wasm.i32_store(0)
        out += wasm.i32_const(IOVEC_OFFSET + 4) + wasm.local_get(1) + wasm.i32_store(0)
        out += wasm.i32_const(0)
        out += wasm.i32_const(IOVEC_OFFSET)
        out += wasm.i32_const(1)
        out += wasm.i32_const(NWRITTEN_OFFSET)
        out += wasm.call(fd_read)
        out += wasm.DROP
        out += wasm.i32_const(NWRITTEN_OFFSET) + wasm.i32_load(0)
        return bytes(out)

    @staticmethod
    def _write_bytes(fd_write):
        out = bytearray()
        out += wasm.i32_const(IOVEC_OFFSET) + wasm.local_get(0) + wasm.i32_store(0)
        out += wasm.i32_const(IOVEC_OFFSET + 4) + wasm.local_get(1) + wasm.i32_store(0)
        out += wasm.i32_const(1)
        out += wasm.i32_const(IOVEC_OFFSET)
        out += wasm.i32_const(1)
        out += wasm.i32_const(NWRITTEN_OFFSET)
        out += wasm.call(fd_write)
        out += wasm.DROP
        return bytes(out)

    @staticmethod
    def _print_i64(write_bytes):
        # locals: 1 ptr i32, 2 negative i32, 3 value i64, 4 digit i64
        out = bytearray()
        out += wasm.i32_const(DIGIT_END) + wasm.local_set(1)
        out += wasm.i32_const(0) + wasm.local_set(2)
        out += wasm.local_get(0) + wasm.local_set(3)

        out += wasm.local_get(3) + wasm.i64_const(0) + wasm.I64_LT_S
        out += wasm.IF + bytes([wasm.VOID])
        out += wasm.i32_const(1) + wasm.local_set(2)
        out += wasm.i64_const(0) + wasm.local_get(3) + wasm.I64_SUB + wasm.local_set(3)
        out += wasm.END

        out += wasm.local_get(3) + wasm.I64_EQZ
        out += wasm.IF + bytes([wasm.VOID])
        out += wasm.i32_const(DIGIT_END - 1) + wasm.i32_const(48) + wasm.i32_store8(0)
        out += wasm.i32_const(DIGIT_END - 1) + wasm.local_set(1)
        out += wasm.ELSE
        out += wasm.BLOCK + bytes([wasm.VOID])
        out += wasm.LOOP + bytes([wasm.VOID])
        out += wasm.local_get(3) + wasm.I64_EQZ + wasm.br_if(1)
        out += wasm.local_get(3) + wasm.i64_const(10) + wasm.I64_REM_U + wasm.local_set(4)
        out += wasm.local_get(1) + wasm.i32_const(1) + wasm.I32_SUB + wasm.LOCAL_TEE + wasm.uleb(1)
        out += wasm.local_get(4) + wasm.I32_WRAP_I64 + wasm.i32_const(48) + wasm.I32_ADD + wasm.i32_store8(0)
        out += wasm.local_get(3) + wasm.i64_const(10) + wasm.I64_DIV_U + wasm.local_set(3)
        out += wasm.br(0)
        out += wasm.END
        out += wasm.END
        out += wasm.END

        out += wasm.local_get(2)
        out += wasm.IF + bytes([wasm.VOID])
        out += wasm.local_get(1) + wasm.i32_const(1) + wasm.I32_SUB + wasm.LOCAL_TEE + wasm.uleb(1)
        out += wasm.i32_const(45) + wasm.i32_store8(0)
        out += wasm.END

        out += wasm.local_get(1)
        out += wasm.i32_const(DIGIT_END) + wasm.local_get(1) + wasm.I32_SUB
        out += wasm.call(write_bytes)
        out += wasm.i32_const(NEWLINE_OFFSET) + wasm.i32_const(1) + wasm.call(write_bytes)
        return bytes(out)

    @staticmethod
    def _print_i32(print_i64):
        out = bytearray()
        out += wasm.local_get(0) + wasm.I64_EXTEND_I32_S + wasm.call(print_i64)
        return bytes(out)


def compile_program(program, fold=True):
    if fold:
        inline_program(program)
        ceval_program(program)
        deadfn_program(program)
        cse_blocks_program(program)
    return Generator(fold).generate(program)
