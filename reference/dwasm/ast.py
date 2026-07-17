"""AST nodes for the D working language.

Every node keeps the line and column of its first token so that errors point at
source.
"""

from dataclasses import dataclass, field
from typing import List, Optional


@dataclass
class Node:
    line: int
    col: int


@dataclass
class Program(Node):
    functions: List["Fn"]
    pages: int = 1
    strdata: bytes = b""
    globals: list = field(default_factory=list)  # (name, type, value, line, col)
    arrays: list = field(default_factory=list)   # (name, type, size, line, col)
    uses_arrays: bool = False


@dataclass
class Param(Node):
    name: str
    type: str


@dataclass
class Fn(Node):
    name: str
    params: List[Param]
    ret: Optional[str]
    body: "Block"
    exported: bool = False
    imported: bool = False
    # position of the name, for the limit messages (the D compiler points there)
    name_line: int = 0
    name_col: int = 0
    # 0.57: a second result type, `-> i32, i32`
    ret2: Optional[str] = None


@dataclass
class Block(Node):
    stmts: List[Node]


@dataclass
class Let(Node):
    name: str
    type: Optional[str]
    value: Node
    # position of the name, for the limit messages
    name_line: int = 0
    name_col: int = 0
    # 0.57: `let a, b = f()` binds two results
    name2: Optional[str] = None


@dataclass
class Assign(Node):
    name: str
    value: Node


@dataclass
class If(Node):
    cond: Node
    then: Block
    other: Optional[Node]


@dataclass
class While(Node):
    cond: Node
    body: Block


@dataclass
class Return(Node):
    value: Optional[Node]
    # 0.57: `return a, b`
    value2: Optional[Node] = None


@dataclass
class Print(Node):
    value: Node


@dataclass
class ExprStmt(Node):
    value: Node


@dataclass
class IntLit(Node):
    value: int


@dataclass
class FloatLit(Node):
    value: float


@dataclass
class BoolLit(Node):
    value: bool


@dataclass
class Var(Node):
    name: str


@dataclass
class Call(Node):
    name: str
    args: List[Node]


@dataclass
class Cast(Node):
    type: str
    value: Node


@dataclass
class Unary(Node):
    op: str
    value: Node


@dataclass
class Binary(Node):
    op: str
    left: Node
    right: Node


@dataclass
class Index(Node):
    name: str
    index: Node


@dataclass
class IndexAssign(Node):
    name: str
    index: Node
    value: Node
