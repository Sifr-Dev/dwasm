# Decisions log

One entry per decision that changed the compiler or a check, newest last. Times are local (Africa/Cairo) and real;
nothing here is backdated. Each entry says what was decided, what it replaced, what it cost and how it was measured.

## 2025-08-19 18:12, 0.24.0: strength reduction for division by a power of two

Decided: `x / 2^k` and `x % 2^k` with `x` a variable and the divisor a literal power of two become shifts. Why: the gap table
put collatz furthest behind clang -O2 and its inner loop is a divide. Cost: the compiler grew 545 bytes; six of seven kernels
unchanged. Result: collatz 313.8 to 109.4 ms. Gate `verify/strength.py`, compared against the unreduced form.

## 2025-08-19 18:18, 0.25.0: inline bounds check for a variable index

Decided: an array access with a variable index carries its own check instead of calling `abounds`. Why: a call per access in the
hottest loops. Result: sieve 69.6 to 48.0 ms. Cost: modules 20 bytes larger. Left open at the time: expression indexes and struct
fields still called the helper, which needed a temporary local.

## 2025-08-19 18:26, 0.26.0: one temporary local per function, no helper call on array access

Decided: every function reserves one extra `i32` local, the first after its parameters, and the emitter uses it as a temporary.
That makes an inline check possible for any index expression (`local.tee`, compare, trap, `local.get`), removes the check from a
literal index inside the array and from every struct field, and removes the call from every array access. Why: the 0.20 struct
sugar cost a call per field access, and 0.25 could not inline an expression index. Cost: 2 to 4 bytes per function for the reserved
local, and 450 bytes of compiler. Result: matmul 11.6 to 8.3 ms, structs 88.6 to 43.3 ms. Replaced: the 0.17 helper call as the
only check, and the 0.20 sugar's per-field call.

## 2025-08-19 18:26, 0.26.0: the seed mode gates every emitted change

Decided: the 0.5.0-seed mode (`FOLD = False` in `reference/dwasm/codegen.py`) must reproduce the Rust-built seed exactly, so every
change to emitted code is gated behind it. Why: `make verify` went red because the seed mode kept the new temporary local and the
new bounds paths, so the Python compiler stopped reproducing the seed. The check was right and the code was wrong.

## 2025-08-19 18:45, 0.27.0: the bounds helper only when a literal index is out of range

Decided: `abounds` is emitted only when some array access has a non-negative literal index at or past the array size, the one case
that still calls it. Why: after 0.26 the helper was dead code in every module whose indexes were variables, expressions or in-range
literals, and dead code still costs a type entry, a function entry and a code entry. Replaced: the 0.17 rule "emit it whenever the
program uses an array". Cost: the compiler grew 147 bytes, more than the 21 bytes saved per module, which is the trade this project
keeps making. Result: no runtime change (as expected for removing unreached code), modules 21 bytes smaller. Gate `verify/helper.py`,
with the v0.26.0 release as the behavioural oracle and `wasm-tools` for the function list. The decision is recorded once, in one
function (`note_bounds`) that both the read and the store path call, because the first version recorded it only on reads and the
emitter's internal check caught it.

## 2025-08-19 18:52, 0.27.0: the scan for the bounds condition is iterative

Decided: `program_needs_bounds` walks the parsed tree with an explicit stack instead of recursive generators. Why: the recursive version
is quadratic in the depth of an expression, because every `yield from` re-walks the generator chain below it. `verify/depth.py` stopped
finishing; the scan alone took over 100 s on a 100,000 deep expression whose compile is 3 s. Now 0.44 s, and depth is green again
(7 shapes x 3 sizes, 0 failed, 21 compared with the Python reference). The gate found a real regression in a change that had nothing to
do with nesting, which is the reason it exists.

## 2025-08-19 19:00, 0.28.0: strength reduction with an expression as the dividend

Decided: `(a + b) / 2^k` and `(a + b) % 2^k` are reduced too, by evaluating the dividend once into the temporary local (`local.tee`)
and reading it back (`local.get`). Why: the 0.24 rule needed the dividend to be a variable because the sequence reads it two or three
times, and the 0.26 temporary removes that limit. Cost: 171 bytes of compiler and 11 bytes per module. Result: the new `midpoint`
kernel, 172.3 to 88.6 ms (0.51 times). Limit kept on purpose: an `i64` expression dividend is not reduced, because the temporary is
`i32` and an `i64` temporary would be a second reserved local per function; that is the next item.

## 2025-08-19 19:00, 0.28.0: the strength gate had to be rewritten before the feature

Decided: `verify/strength.py` now writes the dividend five ways and asserts with `wasm-tools print` that a literal power of two leaves
no signed division or remainder in the module while the divisor-in-a-local form has exactly one. Why: the old gate wrote every dividend
as a variable, so it compared two unreduced forms for an expression dividend and would have passed a compiler that never reduced one.
The feature was written after the gate, and the gate was red first, which is the order that makes a gate mean something.

## 2025-08-19 19:10, 0.29.0: a second temporary local of type i64

Decided: every function reserves two temporaries after its parameters, `i32` and `i64`, and the strength reduction uses the one that
matches the dividend's type; user locals move from one slot after the parameters to two. Why: 0.28 stopped at an `i32` dividend because
an `i64` value through an `i32` temporary is a type error, and leaving half the rule out is not a fix. Cost: 2 bytes per function in the
locals declaration, and 277 bytes of compiler. Result: `bench/gap/midpoint64.dw`, 93.0 to 37.6 ms (0.40 times). The risk in the change
is the shift of every user local index by one, which the bounds gate and the fuzz generator exercise on every run.

## 2025-08-19 19:20, 0.30.0: `&&` and `||` return 0 or 1

Decided: both operators return a boolean and keep short circuit evaluation. Replaced: `&&` returning the right operand's value and
`||` returning 1 or the right operand, which the spec had recorded as a wart kept only because both compilers agreed and the tests
encoded it. Cost: 3 bytes per operator occurrence, 546 bytes of compiler, and two conformance expectations changed on purpose
(`or_value`, `short_or`), plus the reference interpreter. This is a breaking language change, recorded in SPEC section 4. The seed mode
keeps the old code behind `FOLD`, so the Rust-built 0.5.0 seed is still reproduced.

## 2025-08-19 20:40, 0.31.0: the limits are counts, and both compilers check them

Decided: every count limit (constants, globals, arrays, structs, fields, functions, exports, locals, the string area, the source
size) is checked in the Python reference with the same number, the same message and the same position as the compiler in D, and
`verify/limits.py` builds the largest accepted program and the smallest refused one for each and requires the three compilers
(wasmtime, Node, Python) to agree. Why: the reference accepted every one of these overflows and produced a module where D refused,
so the "both compilers accept the same programs" claim stopped at the first limit, and nothing tested it. The conformance suite
only checks accept or reject, so no gate could have noticed.

Two messages changed with it, both only at a limit: `too many exports for this compiler` replaces `the program is too large for
this compiler` for the 4,097th export, and `too many locals in this function for this compiler` replaces two accidental buffer
overflows (the checker's local table at the 65,537th `let`, the emitter's locals buffer at the 65,535th, reported at 1:1 with the
generic message). The largest accepted function is still 65,534 locals; the message now points at the `let` that does not fit.

## 2025-08-19 20:40, 0.31.0: the reference prints the diagnostic, and fails loudly when it cannot answer

Decided: `tools/pydwc.py` prints the message, the source line and the caret, exactly as `01_util.dw` does (only when the line is at
most 200 bytes and the position is inside it), and turns any internal exception into exit code 2 with `internal error: ...` on
standard error. Why: with the caret added, a refusal is byte identical across the three compilers, so the limits gate can compare
the whole text and not just the first line. The exit code fix came from a real find: at 262,143 nested brackets the reference raised
`RecursionError`, printed a traceback to standard error, wrote nothing to standard output and exited 0, which any gate would read as
"accepted with an empty module". The reference's own ceiling is 111,108 brackets, measured, and it is written down in `limits.md`
instead of being hidden.

## 2025-08-19 20:40, 0.31.0: the byte budgets stay out of the reference on purpose

Decided: the reference models counts and the source size, and does not model the byte budgets (24 MiB syntax tree, 1 MiB function
body, 2 MiB code buffer, 2 MiB output buffers, 4 MiB name buffer, the 65,536 byte type section). Why: modelling them means mirroring
the D compiler's buffer layout, allocation order and growth in Python, which would make the reference a copy of the thing it is
supposed to check independently, and one shared mistake would then agree with itself. The cost is one measured divergence, recorded
in `limits.md` and printed by the gate as a note: the type section refuses a function with 65,518 parameters while the reference
compiles it. Every count limit agrees, which is what a program is likely to reach.

## 2025-08-19 20:50, 0.32.0: the seed mode is an argument, not a module flag

Decided: `compile_program(program, fold=False)` and `Generator(folding)` replace the module-level `FOLD = True` in
`reference/dwasm/codegen.py`, and `tools/ddc.py` passes the argument for its one compile of the 0.5.0 source. Why: the flag was process
state, so every compile in the process depended on what ran before it, and the line ddc.py printed ("the Python compiler reproduces
the Rust-built seed") was true only for a setting the line did not name. Both are gone: the parameter is per compile, the printed line
says "folding off", and ddc.py compiles the current source again after the seed compile to show the mode did not leak. No emitted bytes
change: `A == B == C` is still 34,106 bytes and the seed is still reproduced byte for byte.

## 2025-08-19 21:20, 0.33.0: dead code is not emitted

Decided: the emitter drops statements after one that always transfers control (a `return`, or a call to `trap()`), the body of a
`while` whose condition is the literal 0, and the branch an `if` on a literal does not take. Why: all of it was emitted, and it can
never run. Measured on the gate's programs: `while 0 { print(12345); }` 346 to 327 bytes, `if 0 { print(12345); }` 332 to 321, code
after `return` 328 to 322, code after `trap()` 322 to 319, a dead `if` holding a dead `while` 342 to 318. The compiler is 34,925
bytes (34,106 before): the walk that decides whether a dropped region declares a local costs more than the bytes it saves on small
programs, and it is there for the programs where it saves real code.

The rule is conservative on purpose: a region that declares a local anywhere inside it is left in place, because locals are positional
in the locals declaration and a local that is not declared would move the index of every local after it. That is one measured,
documented limitation rather than a subtle way to emit a module that validates but computes the wrong local. The Python reference
does the same, and the elimination is off in the seed mode (folding off), so the Rust-built 0.5.0 seed is still reproduced byte for
byte. Gate: `verify/dead.py`, six dead shapes and three that must keep their code, each checked for the marker constant in
`wasm-tools print`, for validation, for the program's output and for identical bytes from both compilers.

## 2025-08-19 21:35, 0.34.0: loop-invariant code motion

Decided: an expression in a `while` body whose leaves are literals and locals the body never assigns, built only from operators that
cannot trap, is computed once before the loop into a third temporary local, and the body reads it back. Why: it was recomputed on
every iteration, which is work the program does not need. Measured on `s = s + (a * b + 7)` in a 20,000,000 iteration loop: the
v0.33.0 build takes 11.8 ms median (11.5 ms best of five), the 0.34.0 build 10.3 ms (10.2 ms), 1.13 times faster; the module is 393
bytes against 387, because the moved expression costs a `local.set` and a `local.get` and the loop keeps fewer operations.

What may not move, and why: a call, an array read and a read of a global, because a call in the body can change a global and the other
two can trap or change address; a division or remainder, because it can trap and the loop may run zero times; anything that reads a
local the body declares or assigns, because that local is assigned on every iteration. Names are compared by their source text, so a
shadowing declaration in a nested block makes the expression look assigned and costs the optimisation; the program's meaning is the
same either way, and it keeps the two compilers' choice identical.

Three implementation notes. The third temporary local shifts every user local by one slot, so the checker, both compilers and the
locals limit moved together (65,534 lets before, 65,533 now) and the whole gate set was re-run. The hoist is emitted before the block
and loop opcodes by pushing those opcodes as tasks, because the emitter writes them directly otherwise and the value would be
recomputed inside the loop, which is what the first attempt did and `verify/hoist.py` caught. One hoist per loop: a nested loop that
hoists replaces the remembered node, and the enclosing expression is then emitted where it was, which is slower and still correct.
The Python reference needed one extra rule the D compiler gets for free: a local declared in a block inside the loop is not in scope
when the loop is emitted, and it answers "not invariant" there, which is the same answer D reaches through the assignment walk.

Gate: `verify/hoist.py`, three programs that must move an operation out of the loop, three that must not (the loop variable, a
division, an array read, which both compilers reject), each checked in `wasm-tools print` for the operation's position, for
validation, for the program's output and for identical bytes from both compilers. The full set is green: conformance 113/141 on both
compilers, fuzz 387 byte-identical programs on two seeds, ddc `A == B == C` at 36,852 bytes with the seed still reproduced, limits 13
with 0 failures. The compiler is 36,852 bytes against 34,925: about 1,750 of that is the new code in its own source.

## 2025-08-19 21:38, 0.35.0: inlining of one-expression functions

Decided: a call to a function whose body is exactly `return <expr>;`, where the expression holds no call and at most 24 nodes and
reads every parameter at most once, is replaced by a copy of that expression with the arguments substituted, when every argument is a
literal or a name. Why: the call, the frame and the return were work a program with a one-line helper does not need to do on every
iteration. Measured on `s = s + add7(i)` over 20,000,000 iterations: the v0.34.0 build takes 21.0 ms median (20.4 best of five), the
0.35.0 build 12.2 ms (10.8 ms), 1.72 times faster; the module is 392 bytes against 391, because the inline body costs one byte more
than the call it replaces.

Why the arguments must be literals or names: a parameter read at most once means the argument is evaluated once either way, but not in
the same order relative to the other arguments, so an argument with a call or a side effect could move. Why the callee keeps its own
function: dropping it renumbers every function after it in the code section, which is dead function elimination and a separate change
with its own gate. The size therefore does not drop when a helper is called once; the speed does.

Two implementation notes. The rewrite runs at the end of the checker, when every function is checked and every node carries its type,
and it copies nodes rather than sharing them: the callee's body is still emitted as its own function, so a shared subtree would be
rewritten in both places. The first version also stopped at a built-in call without walking its arguments, which left
`memcopy(CLS, class_table(), 256)` uninlined in the compiler's own source; the two compilers then differed by 2 bytes and `ddc`
caught it. A built-in is never inlined, but the calls among its arguments now are.

Gate: `verify/inline.py`, four programs that must lose their call instruction (one parameter, two parameters, a local argument, a
function called twice) and three that must keep it (a parameter read twice, a body with a local, an argument that is itself a call to
a function that is never inlined), each checked in `wasm-tools print` by counting the calls in the caller, for validation, for the
program's output and for identical bytes from both compilers. The full set is green: conformance 113/141 on both compilers, fuzz 387
byte-identical programs on two seeds, ddc `A == B == C` at 38,823 bytes with the 0.5.0 seed still reproduced, limits 13 with 0
failures. The compiler is 38,823 bytes against 36,852: about 2,000 of that is the new code in its own source, less what inlining
saves in it.

## 2025-08-19 21:42, 0.36.0: common subexpression elimination inside one statement

Decided: when both sides of an `i32` binary node are the same expression, built only from names and literals and operators other
than `/` and `%`, the compiler evaluates it once into the first temporary local and reads it back for the second side. Why: it was
computed twice, which is work the program does not need to do. Measured two ways, and the second is the honest headline:

- `s = s + (i*a) * (i*a)` over 20,000,000 iterations: 17.8 ms median before (16.6 best of five), 17.0 ms after (16.4), 1.05 times
  faster, module 383 to 382 bytes.
- `s = s + (i*a+b) * (i*a+b)` over 20,000,000 iterations: 14.9 ms median before (14.7 best), 14.7 ms after (14.4), 1.01 times
  faster, module 395 to 391 bytes.

The second measurement is the one worth reading: wasmtime's own optimizer already removes a duplicate multiply inside one basic block,
so on that runtime the win is almost entirely in the bytes, not the clock. The transformation stays because the compiler's output
should not depend on the engine being clever, and because an interpreter or a minimal engine does not do this. A compiler change that
only pays off elsewhere is worth stating as such rather than dressed up.

What is never commoned: a call (it can have an effect), an array read (it can trap and its address can change), a division or
remainder (it can trap). What is not covered yet: the same expression in two *different* statements, which needs liveness across
statements, and an i64 subexpression, which would need the i64 temporary to be free at that point.

Gate: `verify/cse.py`, three programs that must common (a product, a sum, a product inside a loop body) and four that must not (a
leaf twice, different operands, a division, an array read), each checked by counting the operation inside the function that holds a
marker constant, for validation, for the program's output and for identical bytes from both compilers. The full set is green:
conformance 113/141 on both compilers, fuzz 387 byte-identical programs on two seeds, ddc `A == B == C` at 39,583 bytes with the
0.5.0 seed still reproduced, limits 13 with 0 failures. The compiler is 39,583 bytes against 38,823: about 1,000 of that is the new
code in its own source, and the pass saves a little of it back.

## 2025-08-19 22:13, 0.37.0: dead function elimination with renumbering

Decided: a defined function that no call, export or `main` reaches is not emitted, and every function index after it moves
down. Why: the inliner keeps the callee's own function because dropping it needs renumbering, so a helper inlined at its only
call site still cost a function entry and a body. Measured: the compiler's own module goes from 40,850 to 40,490 bytes, 360
bytes smaller; the seven gap kernels and `examples/primes.dw` are unchanged, because every function in them is called, which
is the honest result: this pass pays only where a program has functions nothing reaches.

How the renumbering is done: a call site, the export section and `_start` all read the function's own definition index out of
the function record (`N_TY` in D, `self.user[name]` in Python), so one pass that writes the new index into that field fixes
every reference at once, with no remap table. A dropped function is marked with -1 and the emit loops skip it. Roots are
`main` and every exported function; imports are not defined functions and are untouched. The pass runs after inlining, in
both compilers, in that order, so both drop the same set.

Gate: `verify/deadfn.py`, six cases, red before the pass existed. An uncalled function, a helper inlined at its only call
site, two uncalled functions where one calls the other, and a function reached only through a third must all lose their
function (counted in `wasm-tools print`, and the constant only the dropped function held must be gone); an exported function
nothing calls and a mutually recursive pair that is called must stay whole. Every case also requires the same output, a valid
module and identical bytes from both compilers. 6 cases, 0 failures.

Adversarial pass: the first gate run had two wrong expectations, which is why it is written from counts rather than from a
diff: a function reached only through a third ends at 6 functions, not 7, because the intermediate function is itself a
one-expression function called once and inlining removes it before this pass sees it. The keep cases are in the gate on
purpose: dropping an exported function would leave an export pointing at nothing, and dropping half a recursive pair would
leave a call to a function that is not there.

How to break it: an exported function nothing calls; a function called only from another function that is itself dead, which
must go with it; a recursive function that is called, which must stay whole; `python3 verify/deadfn.py` after removing the
reachability walk from one compiler, which then disagrees with the other and fails the byte check.

## 2025-08-19 22:19, 0.37.0: two bugs the dead-function work uncovered

The first: a type record wrote its parameter count and result count as single bytes instead of LEB128, so a function with
128 or more parameters produced a module no validator accepts (`function params size is out of bounds`). It was invisible
because no program in the corpus has 128 parameters, and because the limits gate only required the compiler to exit 0 on
the largest accepted program, not that the module it wrote was valid. Both compilers now write the counts as LEB128; the
Python reference already did, so the bytes only change for a function with 128 or more parameters, and every existing
program is byte-identical.

The second: the parameter limit row said 65,517, the type section's byte budget. That number came from a program whose
function was never emitted, and the module was invalid anyway (see above). The real ceiling is the validator's own:
1,000 parameters in one function validates, 1,001 does not, measured with `wasm-tools validate` 1.219.1 and wasmtime
27.0.0. Both compilers now refuse above 1,000 with `too many parameters in this function for this compiler`, so the one
documented divergence between the compilers is gone, and `verify/limits.py` checks that the reference refuses with the
same text instead of noting a divergence.

## 2025-08-19 23:12, 0.38.0: a proved index costs no check, and the two bugs it took to get there

The pass: a walk of a `while` body in source order marks an `a[i]` access when the condition is `i < N` with `N` a literal, the body
holds no `let`, no statement before the access assigns `i`, and the array's size is at most `N`. The mark is written on the index
node and read by the address emitter, so the duplicate index push and the `if ... unreachable` block are not emitted. An assignment
to the index ends the walk rather than stopping it, because an access before that statement is still covered by the condition.

The measurement method mattered more than the numbers, and the first attempt was wrong. `wasmtime run x.wasm` compiles the module
before running it, and on modules this small that compile varied by more than the effect being measured: the same two builds read
1.15x on sieve and 0.74x on matmul. Compiling once with `wasmtime compile` and timing `wasmtime run --allow-precompiled` removed the
noise. The result then: sieve 59.7 to 51.0 ms median (1.17x) and matmul 8.37 to 8.34 (1.00x, unchanged), 41 interleaved rounds.
Every timing claim from here on uses precompiled modules.

Two bugs, both found by the gate. First, stack discipline: the index is already on the stack when the address is computed, and the
check pushed a second copy for the comparison. Skipping the check without skipping the push left an extra value on the stack, so a
proved program printed 27 instead of 90. Second, stores were never proved: a store keeps its index bare in the statement node, and
the marking walk only marked from an index node outward, so a store's index was never marked. A read-only loop emitting zero checks
against a write-only loop emitting one separated the two in a single probe.

Gate: `verify/checkfree.py`, six cases, committed red before the pass existed. Adversarial pass: one keep case was wrong in the
direction that matters, `a[i] = 7; i = i + 2;` under `while i < 10` is safe because the access precedes the increment, and its
replacement (`i = i + 1; a[i] = 7;`) traps on the last iteration, so the keep case is an access after the reassignment under an
`if` guard that keeps it in range.

How to break it: shadow the index with a `let` in the body; index an array larger than the bound; use `a[i + 1]`; access the array
after the index is reassigned; `python3 verify/checkfree.py` after removing the mark from one compiler, where the two then disagree
and the byte check fails.

## 2025-08-19 23:14, 0.39.0: reuse of a value a local already holds, and a measured zero

The pass reuses an expression across statements in one block when an earlier statement stored the same expression in a local and
nothing in between assigns that local or a local the expression reads. The table holds four entries; a nested block, `if`, `while`,
an array store and any statement holding a call clear it.

Measured, and the result is a negative worth recording: nothing in this repository changes. All 133 accept cases and examples and
all ten gap kernels compile to the same bytes as 0.38.0, because none repeats a pure expression across two statements of one block.
The gate's own shapes shrink (365 to 359, 364 to 358 bytes), and the compiler grows from 41,900 to 43,130. It stays because it is
sound, gated and the base for the wider form: reusing an expression no local holds needs the i32 temporary across statements, which
needs a mark the task stack can read at both the producer and the consumer.

Two bugs, both from gates. Unsoundness: an entry was dropped only when the statement assigned the local holding the value, not when
it assigned a local the expression reads, so a reassignment between the two uses reused a stale value (66 printed where 126 was
right). Divergence: the D table is four entries and the Python one was unbounded, so `verify/fold.py` found a program (86, seed 1)
where the compilers wrote different bytes; the reference now caps at four.

Gate: `verify/cse2.py`, five cases, red before the pass existed.

How to break it: assign a local the expression reads between the two uses; a division in the expression; a call between them; the
second use inside an `if` or a loop; `python3 verify/cse2.py` after removing the read-set check from one compiler.

## 2025-08-19 23:20, 0.40.0: three loop invariants, and a measurement that says no

0.34 hoisted one expression per loop. This version collects up to three, each into its own temporary: five temporaries per
function instead of three, user locals two slots further along, and the locals limit 65,533 -> 65,531 in the checker, both
compilers, the limits gate, the specification and the limit table.

Measured: every gap kernel grows by 4 to 8 bytes (collatz 504 -> 512, matmul 672 -> 676, sieve 559 -> 563, structs 445 -> 449),
and a two-invariant loop of 20,000,000 iterations runs at 12.05 ms before and 12.10 ms after over 25 interleaved rounds on
precompiled modules, 1.00x. The recomputation it removes costs nothing measurable, because the JIT already removes it. The change
is kept because the gate proves what it does to the emitted code, not because it made anything faster, and that is written into the
README rather than left implied.

One bug: the first collector dropped the "at least three nodes" rule, so a bare name got a temporary, and the two compilers then
disagreed about the bytes (the D leaf emitter does not consult the hoist list, the Python one does). The rule is back.

Gate: `verify/hoist.py` extended to 11 cases, three red before the pass existed.

How to break it: four invariants in one body, where the fourth stays; a nested loop whose body hoists, which replaces the
enclosing list (slower, still correct); an invariant reading a local the body assigns; `python3 verify/hoist.py` after changing
the collection order in one compiler.

## 2025-08-19 23:25, 0.41.0: the i64 temporary was already there

0.36 limited the intra-statement cse to i32, not because the rule differs but because the emitter only had an i32 temporary at
the time. The i64 temporary arrived in 0.29 for a strength-reduced 64 bit dividend, so an i64 node now commons into it under the
same argument: pure node, no division, and the tee and the read back both finish before any sibling is evaluated.

Measured: `print((a * b) + (a * b))` on i64 locals goes 350 -> 349 bytes and loses one i64.mul per evaluation. One byte is the
whole win, since the tee plus the read back cost four bytes and the removed product cost five. The gap kernels are unchanged. The
compiler grew 43,966 -> 43,996.

Gate: `verify/cse.py` 7 -> 10 cases (an i64 product twice, an i64 sum twice, an i64 division keep case), 0 failures.

How to break it: an i64 division on both sides; an i64 expression differing by one operand; a strength-reduced i64 division next to
a commoned i64 expression in the same statement.

