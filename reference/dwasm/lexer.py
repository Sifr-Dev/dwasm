"""Lexer for the D working language.

The lexer produces a flat token list with line and column numbers. It has no
lookahead beyond one character and no state shared with the parser.
"""

from dataclasses import dataclass

KEYWORDS = {
    "fn", "let", "if", "else", "while", "return", "print", "switch", "case",
    "i32", "i64", "f64", "true", "false",
}

TYPES = {"i32", "i64", "f64"}

# Longest first, so that two character operators win over their prefixes.
PUNCT = [
    "->", "==", "!=", "<=", ">=", "&&", "||",
    "{", "}", "(", ")", ";", ",", ":", "=", "+", "-", "*", "/", "%",
    "<", ">", "!", "[", "]", ".",
]


@dataclass
class Token:
    kind: str
    text: str
    line: int
    col: int

    def __repr__(self):
        return "Token(%s, %r, %d:%d)" % (self.kind, self.text, self.line, self.col)


class LexError(Exception):
    def __init__(self, message, line, col):
        super().__init__("%d:%d: %s" % (line, col, message))
        self.message = message
        self.line = line
        self.col = col


def _is_ident_start(ch):
    return ch.isalpha() or ch == "_"


def _is_ident_char(ch):
    return ch.isalnum() or ch == "_"


def tokenize(source):
    tokens = []
    i = 0
    line = 1
    col = 1
    n = len(source)

    def advance(count=1):
        nonlocal i, line, col
        for _ in range(count):
            if i < n and source[i] == "\n":
                line += 1
                col = 1
            else:
                col += 1
            i += 1

    while i < n:
        ch = source[i]

        if ch in " \t\r\n":
            advance()
            continue

        if ch == "/" and i + 1 < n and source[i + 1] == "/":
            while i < n and source[i] != "\n":
                advance()
            continue

        if ch == "/" and i + 1 < n and source[i + 1] == "*":
            start_line, start_col = line, col
            advance(2)
            closed = False
            while i < n:
                if source[i] == "*" and i + 1 < n and source[i + 1] == "/":
                    advance(2)
                    closed = True
                    break
                advance()
            if not closed:
                raise LexError("unterminated block comment", start_line, start_col)
            continue

        if _is_ident_start(ch):
            start = i
            start_col = col
            while i < n and _is_ident_char(source[i]):
                advance()
            text = source[start:i]
            kind = "keyword" if text in KEYWORDS else "ident"
            tokens.append(Token(kind, text, line, start_col))
            continue

        if ch == '"':
            start = i
            start_col = col
            start_line = line
            advance()
            while True:
                if i >= n or source[i] == "\n":
                    raise LexError("unterminated string literal", start_line, start_col)
                q = source[i]
                advance()
                if q == "\\":
                    advance()
                elif q == '"':
                    break
            tokens.append(Token("str", source[start:i], start_line, start_col))
            continue

        if ch.isdigit():
            start = i
            start_col = col
            while i < n and source[i].isdigit():
                advance()
            kind = "int"
            if i < n and source[i] == "." and i + 1 < n and source[i + 1].isdigit():
                advance()
                while i < n and source[i].isdigit():
                    advance()
                kind = "float"
            text = source[start:i]
            if i < n and _is_ident_char(source[i]):
                raise LexError("invalid numeric literal %r" % (text + source[i]), start_col, line)
            tokens.append(Token(kind, text, line, start_col))
            continue

        for p in PUNCT:
            if source.startswith(p, i):
                tokens.append(Token("punct", p, line, col))
                advance(len(p))
                break
        else:
            raise LexError("unexpected character %r" % ch, line, col)

    tokens.append(Token("eof", "", line, col))
    return tokens
