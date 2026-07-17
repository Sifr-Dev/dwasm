"""A reference interpreter for the D working language.

The interpreter exists so that compiled output can be compared against a second
implementation of the same semantics. Integer behaviour follows WebAssembly:
32 and 64 bit wrapping arithmetic, division that truncates toward zero, a trap on
division by zero, and a trap on the signed overflow case.
"""

from . import ast

I32_MIN, I32_MAX = -2 ** 31, 2 ** 31 - 1
I64_MIN, I64_MAX = -2 ** 63, 2 ** 63 - 1


class Trap(Exception):
    pass


def wrap(value, bits):
    mask = (1 << bits) - 1
    value &= mask
    if value >= 1 << (bits - 1):
        value -= 1 << bits
    return value


def trunc_div(a, b, bits):
    if b == 0:
        raise Trap("integer divide by zero")
    low = -(1 << (bits - 1))
    if a == low and b == -1:
        raise Trap("integer overflow")
    quotient = abs(a) // abs(b)
    if (a < 0) != (b < 0):
        quotient = -quotient
    return wrap(quotient, bits)


def trunc_rem(a, b, bits):
    quotient = trunc_div(a, b, bits)
    return wrap(a - quotient * b, bits)


class Return(Exception):
    def __init__(self, value):
        self.value = value


# the bit built-ins on i32 (SPEC section 3): the shift count is taken modulo 32, shru is logical
BITOPS = {
    "band": lambda a, b: wrap(a & b, 32),
    "bor": lambda a, b: wrap(a | b, 32),
    "bxor": lambda a, b: wrap(a ^ b, 32),
    "shl": lambda a, b: wrap(a << (b % 32), 32),
    "shru": lambda a, b: wrap((a & 0xFFFFFFFF) >> (b % 32), 32),
}


class Frame:
    """A call frame with a stack of scopes, so shadowing behaves like the compiler."""

    def __init__(self, fn, globals_=None):
        self.fn = fn
        self.scopes = [{}]
        self.globals = globals_ if globals_ is not None else {}

    def declare(self, name, value):
        self.scopes[-1][name] = value

    def assign(self, name, value):
        for scope in reversed(self.scopes):
            if name in scope:
                scope[name] = value
                return
        if name in self.globals:
            self.globals[name] = value
            return
        raise KeyError(name)

    def get(self, name):
        for scope in reversed(self.scopes):
            if name in scope:
                return scope[name]
        if name in self.globals:
            return self.globals[name]
        raise KeyError(name)


class Interpreter:
    def __init__(self, program):
        self.functions = {fn.name: fn for fn in program.functions}
        self.counter = 0
        self.output = []
        self.globals = {g[0]: g[2] for g in program.globals}
        self.arrays = {a[0]: ([0] * a[2], a[1]) for a in program.arrays}

    def run(self, steps_limit=10_000_000):
        self.steps = 0
        self.steps_limit = steps_limit
        main = self.functions["main"]
        self.call(main, [])
        return "".join(self.output)

    def tick(self):
        self.steps += 1
        if self.steps > self.steps_limit:
            raise Trap("step limit exceeded")

    def call(self, fn, args):
        frame = Frame(fn, self.globals)
        for param, value in zip(fn.params, args):
            frame.declare(param.name, self.coerce(value, param.type))
        try:
            self.block(fn.body, frame)
        except Return as ret:
            if fn.ret is None:
                return None
            if fn.ret2 is not None:
                return (self.coerce(ret.value[0], fn.ret), self.coerce(ret.value[1], fn.ret2))
            return self.coerce(ret.value, fn.ret)
        if fn.ret is None:
            return None
        raise Trap("function %r fell off its end" % fn.name)

    def coerce(self, value, ty):
        if ty == "i32":
            return wrap(int(value), 32)
        if ty == "i64":
            return wrap(int(value), 64)
        return float(value)

    def block(self, block, frame, new_scope=True):
        if new_scope:
            frame.scopes.append({})
        try:
            for stmt in block.stmts:
                self.stmt(stmt, frame)
        finally:
            if new_scope:
                frame.scopes.pop()

    def stmt(self, node, frame):
        self.tick()
        if isinstance(node, ast.Let) and node.name2 is not None:
            pair = self.eval(node.value, frame)
            frame.declare(node.name, pair[0])
            frame.declare(node.name2, pair[1])
        elif isinstance(node, ast.Let):
            frame.declare(node.name, self.eval(node.value, frame))
        elif isinstance(node, ast.Assign):
            frame.assign(node.name, self.eval(node.value, frame))
        elif isinstance(node, ast.IndexAssign):
            data, ty = self.arrays[node.name]
            i = self.eval(node.index, frame)
            v = self.eval(node.value, frame)
            if not 0 <= i < len(data):
                raise Trap("array index out of bounds")
            data[i] = self.coerce(v, ty)
        elif isinstance(node, ast.Print):
            value = self.eval(node.value, frame)
            self.output.append(str(value) + "\n")
        elif isinstance(node, ast.Return):
            if node.value2 is not None:
                raise Return((self.eval(node.value, frame), self.eval(node.value2, frame)))
            value = None if node.value is None else self.eval(node.value, frame)
            raise Return(value)
        elif isinstance(node, ast.If):
            if self.eval(node.cond, frame) != 0:
                self.block(node.then, frame)
            elif node.other is not None:
                if isinstance(node.other, ast.If):
                    self.stmt(node.other, frame)
                else:
                    self.block(node.other, frame)
        elif isinstance(node, ast.While):
            while self.eval(node.cond, frame) != 0:
                self.tick()
                self.block(node.body, frame)
        elif isinstance(node, ast.ExprStmt):
            self.eval(node.value, frame)
        elif isinstance(node, ast.Block):
            self.block(node, frame)
        else:
            raise NotImplementedError(type(node).__name__)

    def eval(self, node, frame):
        self.tick()
        if isinstance(node, ast.IntLit):
            return self.coerce(node.value, node.ty)
        if isinstance(node, ast.FloatLit):
            return float(node.value)
        if isinstance(node, ast.BoolLit):
            return 1 if node.value else 0
        if isinstance(node, ast.Index):
            data, ty = self.arrays[node.name]
            i = self.eval(node.index, frame)
            if not 0 <= i < len(data):
                raise Trap("array index out of bounds")
            return data[i]
        if isinstance(node, ast.Var):
            return frame.get(node.name)
        if isinstance(node, ast.Cast):
            value = self.eval(node.value, frame)
            if node.type in ("i32", "i64"):
                return wrap(int(value), 32 if node.type == "i32" else 64)
            return float(value)
        if isinstance(node, ast.Unary):
            value = self.eval(node.value, frame)
            if node.op == "!":
                return 1 if value == 0 else 0
            if node.ty == "f64":
                return -value
            return wrap(-value, 32 if node.ty == "i32" else 64)
        if isinstance(node, ast.Binary):
            op = node.op
            if op == "&&":
                # SPEC section 4 (0.30): a boolean. 0 if the left is 0, otherwise 1 if the right is not 0
                if self.eval(node.left, frame) == 0:
                    return 0
                return 1 if self.eval(node.right, frame) != 0 else 0
            if op == "||":
                if self.eval(node.left, frame) != 0:
                    return 1
                return 1 if self.eval(node.right, frame) != 0 else 0
            left = self.eval(node.left, frame)
            right = self.eval(node.right, frame)
            ty = node.left.ty
            bits = 32 if ty == "i32" else 64
            if op == "+":
                return wrap(left + right, bits) if ty != "f64" else left + right
            if op == "-":
                return wrap(left - right, bits) if ty != "f64" else left - right
            if op == "*":
                return wrap(left * right, bits) if ty != "f64" else left * right
            if op == "/":
                return trunc_div(left, right, bits) if ty != "f64" else left / right
            if op == "%":
                return trunc_rem(left, right, bits)
            if op == "==":
                return 1 if left == right else 0
            if op == "!=":
                return 1 if left != right else 0
            if op == "<":
                return 1 if left < right else 0
            if op == ">":
                return 1 if left > right else 0
            if op == "<=":
                return 1 if left <= right else 0
            if op == ">=":
                return 1 if left >= right else 0
            raise NotImplementedError(op)
        if isinstance(node, ast.Call):
            args = [self.eval(arg, frame) for arg in node.args]
            if node.name == "lexit":
                raise SystemExit(1)
            if node.name in BITOPS:
                return BITOPS[node.name](*args)
            fn = self.functions[node.name]
            if fn.imported:
                return self.host(fn, args)
            return self.call(fn, args)
        raise NotImplementedError(type(node).__name__)

    def host(self, fn, args):
        """The test host of host/env.wat: the only imports the interpreter knows."""
        n = fn.name
        if n == "inc":
            return wrap(args[0] + 1, 32)
        if n == "mul64":
            return wrap(args[0] * args[1], 64)
        if n == "half":
            return args[0] * 0.5
        if n == "mix":
            return float(args[0]) + float(args[1]) + args[2]
        if n == "tick":
            self.counter = wrap(self.counter + 1, 32)
            return self.counter
        if n == "bump":
            self.counter = wrap(self.counter + args[0], 32)
            return None
        raise NotImplementedError("host function " + n)


def run(program):
    return Interpreter(program).run()


def run_with_partial_output(program):
    """Returns (output, trap_message). Output written before a trap is kept."""
    interp = Interpreter(program)
    try:
        interp.run()
        return "".join(interp.output), None
    except Trap as exc:
        return "".join(interp.output), str(exc)
