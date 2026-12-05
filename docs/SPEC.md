# D language specification (version 0.41)

This describes the language that `dist/dwc.wasm` (the compiler in D) and `reference/` (the compiler
in Python) both implement. Where the two compilers could differ it says so. The conformance suite
in `conformance/` checks the parts that are stated as requirements. It is a description of what the
compilers do, written from the code and tested against both; it has not been through outside review.

## 1. Lexical structure

Source is bytes. Only ASCII has a meaning; any other byte outside a comment or a string is an error.

- White space: space, tab, carriage return, newline.
- Comments: `// ...` to end of line, and `/* ... */` (not nested). An unclosed block comment is an error.
- Identifier: `[A-Za-z_][A-Za-z0-9_]*`.
- Keywords: `fn let if else while switch case return print i32 i64 f64 true false`.
- Contextual words, special only at the start of a top level item: `export`, `const`, `memory`, `global`, `array`, `import`, `struct`, `static`.
- Integer literal: decimal digits. No sign (a minus is an operator), no hex, no suffix. A literal above
  2^63-1 reads as 0 in the D compiler and the Python compiler.
- Float literal: digits, `.`, digits. No exponent, no leading or trailing dot.
- String literal: `"` ... `"` on one line. Escapes: `\n \t \r \0 \\ \"` and `\xHH` (two hex digits).
  Any other escape is an error. A string literal is an expression of type `i32`: the address of its
  first byte in linear memory. The bytes are followed by one 0 byte. Literals are not shared: two
  equal literals have two addresses. They start at address 256 and grow upward in source order.
- Punctuation: `-> == != <= >= && || { } ( ) [ ] ; , : = + - * / % < > !`

## 2. Grammar

```
program   = { item } ;                       (at least one function, one of them main)
item      = const | memory | global | array | import | struct | static | [ "export" ] fn ;
struct    = "struct" ident "{" ident ":" type { "," ident ":" type } "}" ;
static    = "static" ident ":" ident ";" ;
import    = "import" "fn" ident "(" [ param { "," param } ] ")" [ "->" type ] ";" ;
const     = "const" ident "=" [ "-" ] int ";" ;
memory    = "memory" int ";" ;               (1 to 4096 pages)
global    = "global" ident ":" ( "i32" | "i64" ) "=" [ "-" ] int ";" ;
array     = "array" ident ":" ( "i32" | "i64" ) "[" int "]" ";" ;   (size 1 to 16777216)
fn        = "fn" ident "(" [ param { "," param } ] ")" [ "->" type ] block ;
param     = ident ":" type ;
type      = "i32" | "i64" | "f64" ;
block     = "{" { stmt } "}" ;
stmt      = block
          | "let" ident [ ":" type ] "=" expr ";"
          | "let" ident "," ident "=" ident "(" [ expr { "," expr } ] ")" ";"   (two results)
          | ident "=" expr ";"
          | ident "[" expr "]" "=" expr ";"           (array store)
          | "if" expr block [ "else" ( if-stmt | block ) ]
          | "while" expr block
          | "switch" ident "{" { "case" int block } [ "else" block ] "}"
          | "return" [ expr [ "," expr ] ] ";"
          | "print" "(" expr ")" ";"
          | expr ";" ;
expr      = or ;       or  = and { "||" and } ;     and = eq { "&&" eq } ;
eq        = rel { ("==" | "!=") rel } ;   rel = add { ("<" | "<=" | ">" | ">=") add } ;
add       = mul { ("+" | "-") mul } ;     mul = unary { ("*" | "/" | "%") unary } ;
unary     = ( "-" | "!" ) unary | primary ;
primary   = int | float | string | "true" | "false" | ident
          | type "(" expr ")"            (cast)
          | ident "(" [ expr { "," expr } ] ")"   (call)
          | ident "[" expr "]"                    (array read)
          | "(" expr ")" ;
```

All binary operators are left associative. A constant name in an expression is replaced by its value
before type checking, so a constant hides a local variable or parameter of the same name.

## 3. Types and checking

Types: `i32`, `i64`, `f64`, and for a call used as a statement, void. There is no implicit conversion.

- An integer literal has the type its context asks for (`i64` if the context is `i64`, otherwise `i32`).
  It must fit that type: an `i32` literal is in -2^31..2^31-1. The context is a `let` with a declared
  type, an assignment, an argument, a return, or the other operand of a binary operator.
- A float literal is `f64`. Where an integer type is expected it is an error.
- `true` and `false` are `i32` 1 and 0.
- Arithmetic `+ - * /` needs two operands of one numeric type; `%` the same, but not `f64`.
- Comparisons need two operands of one numeric type and give `i32`.
- `&&`, `||`, `!` and the conditions of `if` and `while` take `i32`.
- Unary minus works on any numeric type. A cast `T(e)` converts between the three numeric types.
- `print` takes `i32` or `i64`.
- A name is declared by `let` or as a parameter. Redeclaring in the same scope is an error; an inner
  block may shadow. Using a name outside its block is an error.
- Functions may be called before their declaration. Names are unique across functions. A function name may
  not be a built-in name. A `const` name may not repeat or be a built-in name.
- `main` takes no parameters and returns `i32` or nothing. The value is ignored.
- A function with a result type must end in a `return` on every path (checked by a simple rule: some
  statement of the body is a `return`, or an `if`/`else` whose branches both always return).
- A call used as a statement may be void; a void value cannot be bound, printed or used in arithmetic.

### Built-ins

| name | type | meaning |
|---|---|---|
| `load8(a)` `load32(a)` | `i32 -> i32` | load; `load8` zero extends |
| `load64(a)` | `i32 -> i64` | load |
| `store8(a, v)` `store32(a, v)` | `i32, i32 -> void` | store; `store8` keeps the low 8 bits |
| `store64(a, v)` | `i32, i64 -> void` | store |
| `band bor bxor shl shru` | `i32, i32 -> i32` | bit and, or, xor, shift left, logical shift right; the shift count is taken modulo 32 |
| `memcopy(d, s, n)` | `i32 x3 -> void` | copy n bytes (overlap safe, WebAssembly `memory.copy`) |
| `memfill(d, v, n)` | `i32 x3 -> void` | fill n bytes with the low byte of v |
| `read_in(a, n)` | `i32, i32 -> i32` | read up to n bytes of standard input to address a; returns the count, 0 at the end |
| `write_out(a, n)` | `i32, i32 -> void` | write n bytes from address a to standard output |
| `trap()` | `-> void` | stop with a trap |

### Globals (0.16)

A `global` is a mutable variable of module scope with a constant initial value, `i32` or `i64` only (an `f64`
global, a float initialiser and `export global` are errors). Its value must fit its type. It is visible in every function,
wherever the declaration is: a function may use a global declared later in the file. A parameter or a local
of the same name hides it inside its scope. A global name may not repeat, may not be a built-in, and may not equal a
`const` name (either order). Reading is `global.get`, assigning is `global.set`; the module gets a global section
(id 6) between memory and exports. Globals are not exported.

### Arrays (0.17)

`array NAME: T[N];` declares a fixed size array of `N` elements of type `i32` or `i64`, zero at the start, kept in linear
memory after the string literals (the program cannot see the address). `NAME[i]` reads and `NAME[i] = v;` writes.
The index is `i32`; an index below 0 or at least `N` traps. A variable index is checked inline (`v >= N` as an unsigned
compare, then `unreachable`); any other index expression is checked inline through the function's temporary local; a
literal index inside the array needs no check. A non-negative literal index at or past `N` calls a small helper
(`abounds`), which the module carries only when the program has such an access. A negative literal is parsed as unary
minus, so it takes the inline check. `v` must have the element type. An array name is not
a value: `print(a)` is an error. Arrays have their own name space: a local or global of the same name does not hide
`a[i]` and `a[i]` does not use it. An array name may not repeat, be a built-in or equal a `const` (either order). The
arrays must fit in the declared memory (`memory`), else the program is rejected. An element is `i32`, `i64`, `f64`, `i8` or `u8`:
`i32` takes four bytes, `i8` and `u8` one, and `i64` and `f64` eight, and the element type is the type of `a[i]` in a write. A
read of an `i8` or `u8` element is `i32`: it is sign extended for `i8` and zero extended for `u8`, so a byte array stores
and loads `i32` values and the low byte is what memory keeps. `i8` and `u8` are element types only, not keywords: a local,
a parameter, a return or a struct field cannot be one.

### Structs (0.20)

`struct P { x: i32, y: i64 }` declares a record type; fields are `i32` or `i64`, at least one, names distinct within the struct,
no trailing comma. Struct names have their own namespace. `static p: P;` declares one zero initialised instance in linear
memory, and `p.x` reads and `p.x = v;` writes a field. A struct must be declared before a `static` of its type; a use of
`p.x` may come before or after the `static` declaration, like any array. A static is not a value: there is no copy, no
parameter, no return value, no address and no nesting of structs, and there are no arrays of structs. The static's name
is separate from locals, parameters, globals and arrays, so `let p: i32 = 1;` and `p.x` can coexist.

Meaning: a static is exactly the arrays `p.x` of one element each (a name no source text can spell otherwise), in field
order, and `p.x` is `p.x[0]`. So the layout rules of arrays apply (8 byte aligned slots, after the string literals, inside
the declared pages), an unknown static or field is the error "unknown array", and every access goes through the bounds
check helper (always passing; it costs a call). This is sugar, chosen because it needs no new instruction; a compact layout
is a possible later change that no program can observe, since there is no address-of.

### Imports (0.18)

`import fn name(a: i32, b: f64) -> i64;` declares a function that the host provides, from the module `env`
under the same name. The signature uses the language's types; a missing `->` means no result. An import is
called like any function and shares the function namespace: a name cannot be an import and a function, be
imported twice, be a built-in, or be `main`. An import cannot be exported, and it may be declared before or
after its uses. Its parameter names must differ. `import` is special only at the start of a top level item.

In the module the imports come after `fd_write` and `fd_read` (if present), in source order, so every defined
function index shifts by the number of imports. The host must supply every import with exactly the declared
signature, or instantiation fails; a host function that traps traps the program. The conformance suite runs
with `host/env.wasm` (source `host/env.wat`) preloaded as `env`: `inc(i32) -> i32` adds 1, `mul64(i64, i64) -> i64`,
`half(f64) -> f64` times 0.5, `mix(i32, i64, f64) -> f64` the sum of its converted arguments, `tick() -> i32` increments
a counter and returns it, `bump(i32)` adds to the counter.

## 4. Semantics

The meaning is that of the WebAssembly the compiler emits. Integers wrap (two's complement) at 32 or 64
bits. `/` and `%` truncate toward zero; division or remainder by zero traps; `i32` minimum divided by -1
traps. Comparison of floats is IEEE 754; `!=` is true for NaN. `f64` to integer casts truncate and trap on NaN
or out of range. Integer to `f64` conversion rounds to nearest even. Operands are evaluated left to right.

- `a && b`: if `a` is 0 the value is 0 and `b` is not evaluated; otherwise the value is 1 if `b` is not 0, else 0.
- `a || b`: if `a` is not 0 the value is 1 and `b` is not evaluated; otherwise the value is 1 if `b` is not 0, else 0.
  Both are booleans, always 0 or 1, and both short circuit. Before 0.30 the value of `&&` was the right operand's value
  (`7 && 9` was 9) and `||` was 1 or the right operand; that wart is gone, and the tests that encoded it were changed.
- `print(e)` writes the value in decimal, a minus sign for negatives, and a newline, to standard output.
- Memory is one linear memory of the declared page count (default 1, 64 KiB each). An access outside it traps.
  Addresses 0 to 255 hold the runtime's own data (newline, digit buffer, I/O vectors) and a program must not
  write there; string literals start at 256. Nothing else is reserved: the program owns the rest.
- The module exports `_start` (calls `main`) and `memory`, then each `export fn` in source order. `_start` and
  `memory` cannot be used as an export name. The module imports `fd_write` from `wasi_snapshot_preview1`, and
  `fd_read` only if the program calls `read_in`. Imports declared with `import fn` (section 3) follow them.
- Running a program means instantiating it and calling `_start`. A trap ends the run with a non-zero exit status;
  output already written stays written.

### Dead code (0.33)

Code that can never run is not emitted: the statements after one that always transfers control (`return`, or a call to
`trap()`), the body of a `while` whose condition is the literal `0`, and the branch an `if` on a literal does not take. This
changes no program's meaning, only its size. One limitation, on purpose: a region that declares a local is left in place,
because locals are positional in the locals declaration and dropping one would move the index of every local after it.

### Constant folding (0.21)

A compiler may replace an expression built only from integer literals, unary `-` and `!`, and the binary operators other than `&&` and `||`
by its value. The value is the one the program would compute at run time: `i32` and `i64` arithmetic wraps, comparisons give 0 or 1.
It must not fold a division or remainder by zero, or of the minimum value by -1: those trap at run time and stay in the program.
This changes no observable behaviour, only the size of the module. The reference compilers (D and Python) fold with the same rules, up to a
nesting depth of 40, and past that depth emit the expression unfolded; the byte-identity check depends on that depth being the same.

### Loop-invariant code motion (0.34)

A compiler may evaluate an expression inside a `while` body once, before the loop, and have the body read the value back, when the
expression cannot change between iterations and cannot trap. It may only move an expression whose leaves are integer literals and
locals the loop body never assigns, built from operators other than `/` and `%`, and it may not move a call, an array read, or a read
of a global, because a call in the body can change a global and the other three can trap or change address. It must not move an
expression that reads a local the body declares: that local is assigned on every iteration. Hoisting an expression the loop would
otherwise evaluate zero times is allowed only because a hoistable expression cannot trap.
This changes no observable behaviour, only the size and speed of the module. The reference compilers (D and Python) hoist with the
same rules, the same depth limit of 64, and the same choice of expression, so the byte-identity check holds. The hoisted value lives
in a third temporary local, which is why user locals start three slots after the parameters.

### Inlining of one-expression functions (0.35)

A compiler may replace a call by the callee's expression when the callee's body is exactly `return <expr>;`, the expression holds no
call and at most 24 nodes, the function returns a value, and every parameter is read at most once in it; and when every argument at
the call site is an integer, float, boolean or name literal, so the order the arguments are evaluated in cannot matter. The
substituted expression must be a copy: the callee keeps its own function, so its body is still emitted, and a shared node would change
both.
This changes no observable behaviour, only the size and speed of the module. The reference compilers (D and Python) inline with the
same rules, the same depth limit of 64 on the walk, and the same choice of call sites, so the byte-identity check holds. The callee's
own function is kept: dropping it would renumber every function after it, which is a separate transformation.

### Common subexpressions inside one statement (0.36)

A compiler may evaluate a subexpression once and read it back when both sides of a binary node are the same expression, built only
from names and literals and operators other than `/` and `%`, and when the node is `i32`. It may not common a call, an array read, a
division or a remainder: each can trap or have an effect, and the two sides would then not be the same computation.
This changes no observable behaviour, only the size and speed of the module. The reference compilers (D and Python) common with the
same rules and the same choice of node, so the byte-identity check holds. The value lives in the first temporary local, the one the
array index check and the strength reduction use, which is free at that point in the statement.

### Dead functions (0.37)

A compiler may leave out a function that nothing reaches, where the roots are `main`, every exported
function and every imported function, and the edges are the calls in a reachable body. Leaving one out
moves the index of every function after it down by one, in the function section, the code section, the
export section and every `call` immediate; the module is otherwise the same.
This changes no observable behaviour: a function that is not emitted cannot be called, and an exported
function is a root, so an export never points at a function that is gone. The reference compilers (D and
Python) compute the same roots and the same edges in the same order, so the byte-identity check holds.
It runs after inlining, so a function that was inlined at its only call site is dropped here.

### Bounds check removal (0.38)

A compiler may omit the bounds check on an array access `a[i]` in the body of a `while` whose condition is `i < N` with `N` a
literal, when the body holds no `let`, no statement before the access assigns `i`, and the array's size is at most `N`. The check
is the only thing omitted; the address computation is the same.
This changes no observable behaviour: the condition guarantees `0 <= i < N` and `N` is at most the size at that point, so the
check could not trap. An access after a statement that assigns `i` keeps its check, and so does every access in a body that
declares any `let`. The reference compilers (D and Python) prove with the same rules, the same walk order and the same choice of
access, so the byte-identity check holds.

### Reuse of a value a local already holds (0.39)

A compiler may replace a subexpression in a statement by a read of a local when an earlier statement in the same block assigned
that local the same expression, no statement in between assigns that local or any local the expression reads, the expression is
built only from names and literals with operators that cannot trap, and no statement in between holds a call. A nested block,
`if` or `while` between the two ends the reuse.
This changes no observable behaviour: the expression is pure, so its value cannot have changed while the local was not assigned.
The reference compilers (D and Python) reuse with the same rules, the same table size and the same order, so the byte-identity
check holds.

### Three loop invariants (0.40)

A compiler may compute up to three loop-invariant expressions once before a `while` and read each back from its own temporary
inside the body, where an expression is invariant when its leaves are literals and locals the body does not assign, it is built
only from operators that cannot trap, and it holds at least three nodes. The reference compilers (D and Python) collect the same
three nodes in the same order, so the byte-identity check holds.
This changes no observable behaviour, only the size and speed of the module: a hoisted expression is computed once instead of
once per iteration, and an expression that would trap is never hoisted because the loop may run zero times.

### Common subexpressions of either integer width (0.41)

A compiler may evaluate one side of a binary node once and read it back when both sides are the same expression, built only from
names and literals and operators other than `/` and `%`, when the node is `i32` or `i64`, and when the expression holds at least
three nodes. The value lives in the temporary local of that width. The reference compilers (D and Python) common with the same
rules and the same choice of node, so the byte-identity check holds.
This changes no observable behaviour: a call, an array read, a division and a remainder are never commoned, so the two evaluations
the rule replaces could not have trapped or had an effect.

### Two results

A function may declare two result types, `fn f(a: i32) -> i32, i64`, and return two values,
`return a, i64(a);`. The two values travel on the operand stack: the function's type in the type
section carries two results, and no memory is involved. A call that leaves two values is allowed in
exactly two places, a `let` with two names, which binds both in order, and a statement of its own,
which drops both:

    let q, r = divmod(17, 5);      // q is the first result, r the second
    divmod(17, 5);                 // both are dropped

Everywhere else it is an error, because one of the two values would be lost: in an expression, as an
argument, as a condition, or inside `print`. A function with two results cannot be `main`, and it is
never inlined.

### switch

`switch x { case 0 { A } case 1 { B } else { C } }` runs exactly one of the bodies: the one whose label
equals `x`, or the `else` body when no label does, or nothing when no label does and there is no `else`.
A case body does not fall through into the next one, and there is no `break`.

The statement means the chain it is written as,

```
if x == 0 { A } else { if x == 1 { B } else { C } }
```

and both compilers build that chain, so the meaning is the meaning of the chain and nothing else. The
subject is a name, not an expression, so testing a case reads it and a switch never evaluates an expression
more than once. Labels are integer literals without a sign, they must be distinct, and there must be at
least one case; a switch with no case and a repeated label are errors.

Both compilers then lower that chain to one `br_table` when at least three cases have labels inside a table
of at most 64 slots and the table is at most four times the number of cases: a slot with no case branches to
the `else` part, and a chain with no `else` part branches past the switch. Every other chain stays a chain.
The two lowerings run the same program, and which one a compiler picks is not observable.


## 5. Errors

A program that breaks a rule is rejected: no module is produced. The D compiler prints `line:col: message` on
standard output, then the source line and a caret under the column, and traps (non-zero exit). The Python
compiler prints the same text for the same program, including the excerpt and the caret.

A rejected program exits 1. The D compiler ends a diagnostic by calling `proc_exit(1)` from WASI, so the
status is 1 under every host and nothing is printed to standard error; the Python compiler raises its own
error and exits 1 as well. The compiler therefore imports three WASI functions (`fd_write`, `fd_read` when the
program reads input, and `proc_exit`), and a host must provide all three.

That third import arrived in 0.64, and it could not be added the obvious way: the first stage of the bootstrap
is a fixed module that rejects any name it does not already know, so a new built-in could not simply appear in
the source. The bootstrap is staged instead. The one line that calls it carries its own stage-1 replacement
(`lexit(); // @stage1=trap();`), `tools/bootstrap.py` swaps exactly that line when it compiles stage 1, and
stage 2 and stage 3 compile the real source. The chain still starts from the 0.5.0 seed and stage 2 still
equals stage 3.
suite requires only rejection; the text and the position are not part of the language, but `verify/diag.py`
and `verify/limits.py` check that both compilers agree on them. The first error ends the
compile. Both compilers accept the same programs on the conformance suite and the fuzz corpus; the suite
does not prove that they accept exactly the same set in general.

## 6. Implementation limits (not part of the language)

Each limit is a measured pair, the largest accepted program and the smallest refused one, gated by
`verify/limits.py` on both hosts and against the Python reference:

| limit | largest accepted |
| --- | --- |
| source | 4,194,303 bytes |
| constants | 16,384 |
| globals | 1,024 |
| arrays (and one per static field) | 1,024 |
| structs | 256 |
| fields in all structs | 2,048 |
| functions, defined and imported | 30,000 |
| exports | 4,096 |
| string literal | 16,127 bytes |
| locals in one function | 65,531 |
| parameters in one function | 1,000 |
| nested brackets | 262,143 |
| memory | 1 to 4096 pages |

Exceeding one is an error, not a miscompile. `limits.md` has the message for each, and the byte budgets
(the syntax tree, the function body, the code buffer) that no count covers.

## 7. Known gaps in this specification

- Float to string is not in the language (print takes integers only).
- Behaviour of a literal above 2^63-1 is inherited, not designed.
- The type rule for the context of integer literals is stated in prose from the Python checker; the D checker
  is the same on every program tested (fuzz and suite) but there is no proof.
