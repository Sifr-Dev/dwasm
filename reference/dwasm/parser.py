"""Recursive descent parser for the D working language.

Precedence, lowest to highest: || then && then equality then relational then
additive then multiplicative then unary then postfix and primary.
"""

from .ast import (
    Assign, Binary, Block, BoolLit, Call, Cast, ExprStmt, FloatLit, Fn, If,
    IntLit, Index, IndexAssign, Let, Param, Print, Program, Return, Unary, Var, While,
)
from .lexer import LexError, TYPES, tokenize

# The hard limits of the compiler in D (0.31), with the same numbers and the same
# messages, so a program at or past a limit is refused identically by both.
MAX_SOURCE = 4194304       # bytes; a source this large is refused
MAX_CONSTS = 16384
MAX_GLOBALS = 1024
MAX_ARRAYS = 1024          # shared by `array` declarations and one per static field
MAX_STRUCTS = 256
MAX_FIELDS = 2048          # in all structs together
MAX_FUNCTIONS = 30000      # defined and imported together
MAX_EXPORTS = 4096
MAX_STRDATA = 16384        # the string area: addresses 256 to 16384
MAX_LOCALS = 65536         # per function, including the two temporaries
MAX_PARAMS = 1000          # 0.37: the validator's ceiling, measured (1,000 yes, 1,001 no)

BINARY_LEVELS = [
    {"||"},
    {"&&"},
    {"==", "!="},
    {"<", "<=", ">", ">="},
    {"+", "-"},
    {"*", "/", "%"},
]


class ParseError(Exception):
    def __init__(self, message, line, col, excerpt=True):
        super().__init__("%d:%d: %s" % (line, col, message))
        self.message = message
        self.line = line
        self.col = col
        # False for an error raised before the source is read, where the D compiler
        # prints an empty excerpt line (the source-size limit)
        self.excerpt = excerpt


class Parser:
    def __init__(self, tokens):
        self.tokens = tokens
        self.pos = 0
        self.consts = {}
        self.globals = []
        self.global_names = set()
        self.arrays = []
        self.array_names = set()
        self.structs = {}
        self.nfields = 0
        self.nexports = 0
        self.statics = set()
        self.uses_arrays = False
        self.pages = 1
        self.strdata = bytearray()

    @property
    def tok(self):
        return self.tokens[self.pos]

    def peek(self, offset=1):
        index = min(self.pos + offset, len(self.tokens) - 1)
        return self.tokens[index]

    def at(self, text):
        return self.tok.text == text and self.tok.kind in ("punct", "keyword")

    def accept(self, text):
        if self.at(text):
            token = self.tok
            self.pos += 1
            return token
        return None

    def expect(self, text):
        token = self.accept(text)
        if token is None:
            raise ParseError("expected %r, found %r" % (text, self.tok.text or "end of input"),
                             self.tok.line, self.tok.col)
        return token

    def expect_ident(self):
        if self.tok.kind != "ident":
            raise ParseError("expected an identifier, found %r" % (self.tok.text or "end of input"),
                             self.tok.line, self.tok.col)
        token = self.tok
        self.pos += 1
        return token

    def parse_program(self):
        functions = []
        line, col = self.tok.line, self.tok.col
        while self.tok.kind != "eof":
            exported = False
            if self.tok.kind == "ident" and self.tok.text == "const":
                self.parse_const()
                continue
            if self.tok.kind == "ident" and self.tok.text == "global":
                self.parse_global()
                continue
            if self.tok.kind == "ident" and self.tok.text == "array":
                self.parse_array()
                continue
            if self.tok.kind == "ident" and self.tok.text == "struct":
                self.parse_struct()
                continue
            if self.tok.kind == "ident" and self.tok.text == "static":
                self.parse_static()
                continue
            if self.tok.kind == "ident" and self.tok.text == "memory":
                self.parse_memory()
                continue
            if self.tok.kind == "ident" and self.tok.text == "import":
                self.pos += 1
                functions.append(self.parse_fn(imported=True))
                continue
            if self.tok.kind == "ident" and self.tok.text == "export":
                self.pos += 1
                exported = True
            name_tok = self.peek()
            fn = self.parse_fn()
            if exported:
                if fn.name in ("_start", "memory"):
                    raise ParseError("this name is already an export of the module", name_tok.line, name_tok.col)
                if self.nexports >= MAX_EXPORTS:
                    raise ParseError("too many exports for this compiler", fn.name_line, fn.name_col)
                self.nexports += 1
                fn.exported = True
            functions.append(fn)
        if not functions:
            raise ParseError("a program needs at least one function", line, col)
        prog = Program(line, col, functions, self.pages, bytes(self.strdata), self.globals, self.arrays)
        prog.uses_arrays = self.uses_arrays
        return prog

    def parse_signed_int(self):
        negative = self.accept("-") is not None
        if self.tok.kind != "int":
            raise ParseError("expected an integer literal", self.tok.line, self.tok.col)
        v = int(self.tok.text)
        if v > 2 ** 63 - 1:
            v = 0
        self.pos += 1
        return -v if negative else v

    def parse_const(self):
        self.pos += 1
        name = self.expect_ident()
        if name.text in self.consts:
            raise ParseError("constant is declared twice", name.line, name.col)
        from .check import INTRINSICS
        if name.text in INTRINSICS:
            raise ParseError("this name is a built-in", name.line, name.col)
        if name.text in self.global_names:
            raise ParseError("this name is a global", name.line, name.col)
        if name.text in self.array_names:
            raise ParseError("this name is an array", name.line, name.col)
        self.expect("=")
        value = self.parse_signed_int()
        self.expect(";")
        if len(self.consts) >= MAX_CONSTS:
            raise ParseError("too many constants for this compiler", name.line, name.col)
        self.consts[name.text] = value

    def parse_array(self):
        self.pos += 1
        name = self.expect_ident()
        from .check import INTRINSICS
        if name.text in self.array_names:
            raise ParseError("array is declared twice", name.line, name.col)
        if name.text in INTRINSICS:
            raise ParseError("this name is a built-in", name.line, name.col)
        if name.text in self.consts:
            raise ParseError("this name is a constant", name.line, name.col)
        self.expect(":")
        ty_tok = self.tok
        # i8 and u8 are element types only: they are not keywords, so a local, a parameter, a return
        # or a struct field still cannot be one, and only this position reads them
        if ty_tok.kind == "ident" and ty_tok.text in ("i8", "u8"):
            self.pos += 1
            ty = ty_tok.text
        else:
            ty = self.parse_type()
        if ty not in ("i32", "i64", "f64", "i8", "u8"):
            raise ParseError("an array is i32, i64, f64, i8 or u8", ty_tok.line, ty_tok.col)
        self.expect("[")
        n_tok = self.tok
        n = self.parse_signed_int()
        if n < 1 or n > 16777216:
            raise ParseError("array size must be 1 to 16777216", n_tok.line, n_tok.col)
        self.expect("]")
        self.expect(";")
        if len(self.arrays) >= MAX_ARRAYS:
            raise ParseError("too many arrays for this compiler", name.line, name.col)
        self.array_names.add(name.text)
        self.arrays.append((name.text, ty, n, name.line, name.col))

    def parse_struct(self):
        self.pos += 1
        name = self.expect_ident()
        if name.text in self.structs:
            raise ParseError("struct is declared twice", name.line, name.col)
        if len(self.structs) >= MAX_STRUCTS:
            raise ParseError("too many structs for this compiler", name.line, name.col)
        self.expect("{")
        fields = []
        while True:
            f = self.expect_ident()
            if any(f.text == g for g, _t in fields):
                raise ParseError("field is declared twice", f.line, f.col)
            self.expect(":")
            ty_tok = self.tok
            ty = self.parse_type()
            if ty not in ("i32", "i64"):
                raise ParseError("a field is i32 or i64", ty_tok.line, ty_tok.col)
            if self.nfields >= MAX_FIELDS:
                raise ParseError("too many fields for this compiler", f.line, f.col)
            self.nfields += 1
            fields.append((f.text, ty))
            if not self.accept(","):
                break
        self.expect("}")
        self.structs[name.text] = fields

    def parse_static(self):
        """static s: S; makes one single element array per field, named "s.field", in field order"""
        self.pos += 1
        name = self.expect_ident()
        from .check import INTRINSICS
        if name.text in self.statics:
            raise ParseError("static is declared twice", name.line, name.col)
        if name.text in INTRINSICS:
            raise ParseError("this name is a built-in", name.line, name.col)
        if name.text in self.consts:
            raise ParseError("this name is a constant", name.line, name.col)
        self.expect(":")
        st = self.expect_ident()
        if st.text not in self.structs:
            raise ParseError("unknown struct", st.line, st.col)
        self.expect(";")
        self.statics.add(name.text)
        for fname, fty in self.structs[st.text]:
            if len(self.arrays) >= MAX_ARRAYS:
                raise ParseError("too many arrays for this compiler", name.line, name.col)
            self.array_names.add(name.text + "." + fname)
            self.arrays.append((name.text + "." + fname, fty, 1, name.line, name.col))

    def parse_global(self):
        self.pos += 1
        name = self.expect_ident()
        from .check import INTRINSICS
        if name.text in self.global_names:
            raise ParseError("global is declared twice", name.line, name.col)
        if name.text in INTRINSICS:
            raise ParseError("this name is a built-in", name.line, name.col)
        if name.text in self.consts:
            raise ParseError("this name is a constant", name.line, name.col)
        self.expect(":")
        ty_tok = self.tok
        ty = self.parse_type()
        if ty not in ("i32", "i64"):
            raise ParseError("a global is i32 or i64", ty_tok.line, ty_tok.col)
        self.expect("=")
        vtok = self.tok
        v = self.parse_signed_int()
        lo, hi = (-2 ** 31, 2 ** 31 - 1) if ty == "i32" else (-2 ** 63, 2 ** 63 - 1)
        if v < lo or v > hi:
            raise ParseError("the value does not fit the type", vtok.line, vtok.col)
        self.expect(";")
        if len(self.globals) >= MAX_GLOBALS:
            raise ParseError("too many globals for this compiler", name.line, name.col)
        self.global_names.add(name.text)
        self.globals.append((name.text, ty, v, name.line, name.col))

    def parse_memory(self):
        self.pos += 1
        tok = self.tok
        v = self.parse_signed_int()
        if v < 1 or v > 4096:
            raise ParseError("memory takes a page count from 1 to 4096", tok.line, tok.col)
        self.expect(";")
        self.pages = v

    def string_literal(self, token):
        raw = token.text[1:-1]
        address = 256 + len(self.strdata)
        i = 0
        while i < len(raw):
            c = raw[i]
            i += 1
            if c != "\\":
                self.strdata.append(ord(c))
                continue
            x = raw[i] if i < len(raw) else ""
            i += 1
            simple = {"n": 10, "t": 9, "r": 13, "0": 0, "\\": 92, '"': 34}
            if x in simple:
                self.strdata.append(simple[x])
            elif x == "x":
                hx = raw[i:i + 2]
                self.strdata.append(int(hx, 16))
                i += 2
            else:
                raise ParseError("unknown escape in string literal", token.line, token.col)
        self.strdata.append(0)
        if 256 + len(self.strdata) > MAX_STRDATA:
            raise ParseError("too many string literals for the string area", token.line, token.col)
        return IntLit(token.line, token.col, address)

    def parse_fn(self, imported=False):
        start = self.expect("fn")
        name = self.expect_ident()
        self.expect("(")
        params = []
        if not self.at(")"):
            while True:
                pname = self.expect_ident()
                self.expect(":")
                ptype = self.parse_type()
                params.append(Param(pname.line, pname.col, pname.text, ptype))
                if not self.accept(","):
                    break
        self.expect(")")
        ret = None
        ret2 = None
        if self.accept("->"):
            ret = self.parse_type()
            # 0.57: a second result type
            if self.accept(","):
                ret2 = self.parse_type()
        if imported:
            self.expect(";")
            fn = Fn(start.line, start.col, name.text, params, ret, None,
                    name_line=name.line, name_col=name.col, ret2=ret2)
            fn.imported = True
            return fn
        body = self.parse_block()
        return Fn(start.line, start.col, name.text, params, ret, body,
                  name_line=name.line, name_col=name.col, ret2=ret2)

    def parse_type(self):
        if self.tok.kind == "keyword" and self.tok.text in TYPES:
            token = self.tok
            self.pos += 1
            return token.text
        raise ParseError("expected a type, found %r" % (self.tok.text or "end of input"),
                         self.tok.line, self.tok.col)

    def parse_block(self):
        start = self.expect("{")
        stmts = []
        while not self.at("}"):
            if self.tok.kind == "eof":
                raise ParseError("unterminated block", start.line, start.col)
            stmts.append(self.parse_stmt())
        self.expect("}")
        return Block(start.line, start.col, stmts)

    def parse_stmt(self):
        if self.at("{"):
            return self.parse_block()
        if self.at("let"):
            start = self.expect("let")
            name = self.expect_ident()
            # 0.57: `let a, b = f()` takes two results
            name2 = None
            if self.accept(","):
                name2 = self.expect_ident()
            declared = None
            if self.accept(":"):
                declared = self.parse_type()
            self.expect("=")
            value = self.parse_expr()
            self.expect(";")
            return Let(start.line, start.col, name.text, declared, value,
                       name_line=name.line, name_col=name.col,
                       name2=name2.text if name2 is not None else None)
        if self.at("if"):
            return self.parse_if()
        if self.at("switch"):
            return self.parse_switch()
        if self.at("while"):
            start = self.expect("while")
            cond = self.parse_expr()
            body = self.parse_block()
            return While(start.line, start.col, cond, body)
        if self.at("return"):
            start = self.expect("return")
            value = None
            value2 = None
            if not self.at(";"):
                value = self.parse_expr()
                # 0.57: `return a, b`
                if self.accept(","):
                    value2 = self.parse_expr()
            self.expect(";")
            return Return(start.line, start.col, value, value2=value2)
        if self.at("print"):
            start = self.expect("print")
            self.expect("(")
            value = self.parse_expr()
            self.expect(")")
            self.expect(";")
            return Print(start.line, start.col, value)
        if self.tok.kind == "ident" and self.peek().text == "=" and self.peek().kind == "punct":
            name = self.expect_ident()
            self.expect("=")
            value = self.parse_expr()
            self.expect(";")
            return Assign(name.line, name.col, name.text, value)
        expr = self.parse_expr()
        if isinstance(expr, Index) and self.at("="):
            self.expect("=")
            value = self.parse_expr()
            self.expect(";")
            return IndexAssign(expr.line, expr.col, expr.name, expr.index, value)
        self.expect(";")
        return ExprStmt(expr.line, expr.col, expr)

    def parse_switch(self):
        """0.56: `switch x { case 0 { ... } case 1 { ... } else { ... } }` is the chain it means,
        `if x == 0 { ... } else { if x == 1 { ... } else { ... } }`. The emitter lowers that chain to one
        br_table when the labels fit a table. The subject is a name or an integer literal, so a case that is
        tested reads it once."""
        start = self.expect("switch")
        subj = self.parse_expr()
        if not isinstance(subj, Var):
            raise ParseError("a switch subject must be a name", start.line, start.col)
        self.expect("{")
        head = None
        tail = None
        labels = []
        while self.at("case"):
            self.expect("case")
            tok = self.tok
            if tok.kind != "int":
                raise ParseError("expected an integer literal after case", tok.line, tok.col)
            self.pos += 1
            v = int(tok.text)
            # the D lexer reads a literal above 2^63-1 as 0, so this side does too
            if v > 9223372036854775807:
                v = 0
            if v < 0 or v > 2147483647:
                raise ParseError("a case label must be between 0 and 2147483647", tok.line, tok.col)
            if v in labels:
                raise ParseError("duplicate case label", tok.line, tok.col)
            labels.append(v)
            body = self.parse_block()
            cond = Binary(start.line, start.col, "==",
                              Var(subj.line, subj.col, subj.name), IntLit(tok.line, tok.col, v))
            els = Block(start.line, start.col, [])
            node = If(start.line, start.col, cond, body, els)
            if head is None:
                head = node
            else:
                tail.stmts = [node]
            tail = els
        if not labels:
            raise ParseError("a switch needs at least one case", start.line, start.col)
        if self.accept("else"):
            body = self.parse_block()
            tail.stmts = body.stmts
        self.expect("}")
        return head

    def parse_if(self):
        start = self.expect("if")
        cond = self.parse_expr()
        then = self.parse_block()
        other = None
        if self.accept("else"):
            if self.at("if"):
                other = self.parse_if()
            else:
                other = self.parse_block()
        return If(start.line, start.col, cond, then, other)

    def parse_expr(self, level=0):
        if level >= len(BINARY_LEVELS):
            return self.parse_unary()
        left = self.parse_expr(level + 1)
        while self.tok.kind == "punct" and self.tok.text in BINARY_LEVELS[level]:
            op = self.tok.text
            token = self.tok
            self.pos += 1
            right = self.parse_expr(level + 1)
            left = Binary(token.line, token.col, op, left, right)
        return left

    def parse_unary(self):
        if self.tok.kind == "punct" and self.tok.text in ("-", "!"):
            token = self.tok
            self.pos += 1
            return Unary(token.line, token.col, token.text, self.parse_unary())
        return self.parse_primary()

    def parse_primary(self):
        token = self.tok
        if token.kind == "int":
            self.pos += 1
            return IntLit(token.line, token.col, int(token.text))
        if token.kind == "str":
            self.pos += 1
            return self.string_literal(token)
        if token.kind == "float":
            self.pos += 1
            return FloatLit(token.line, token.col, float(token.text))
        if token.kind == "keyword" and token.text in ("true", "false"):
            self.pos += 1
            return BoolLit(token.line, token.col, token.text == "true")
        if token.kind == "keyword" and token.text in TYPES:
            self.pos += 1
            self.expect("(")
            value = self.parse_expr()
            self.expect(")")
            return Cast(token.line, token.col, token.text, value)
        if token.kind == "ident":
            self.pos += 1
            if self.accept("("):
                args = []
                if not self.at(")"):
                    while True:
                        args.append(self.parse_expr())
                        if not self.accept(","):
                            break
                self.expect(")")
                return Call(token.line, token.col, token.text, args)
            if self.at("["):
                self.pos += 1
                idx = self.parse_expr()
                self.expect("]")
                self.uses_arrays = True
                return Index(token.line, token.col, token.text, idx)
            if self.at("."):
                self.pos += 1
                field = self.expect_ident()
                self.uses_arrays = True
                return Index(token.line, token.col, token.text + "." + field.text, IntLit(token.line, token.col, 0))
            if token.text in self.consts:
                return IntLit(token.line, token.col, self.consts[token.text])
            return Var(token.line, token.col, token.text)
        if token.kind == "punct" and token.text == "(":
            self.pos += 1
            value = self.parse_expr()
            self.expect(")")
            return value
        raise ParseError("expected an expression, found %r" % (token.text or "end of input"),
                         token.line, token.col)


def parse(source):
    if len(source) >= MAX_SOURCE:
        raise ParseError("the source is larger than this compiler accepts", 1, 1, excerpt=False)
    try:
        tokens = tokenize(source)
    except LexError as exc:
        raise ParseError(exc.message, exc.line, exc.col) from None
    return Parser(tokens).parse_program()
