# dwasm

**English** | [العربية](README.ar.md)

A compiler for the D language that is itself a WebAssembly module, and is written in D. It reads a D source file on standard input and writes a WebAssembly binary to standard output. `dist/dwc.wasm` is the compiler: 78,650 bytes, with no Rust, C or other language in the tree. The only thing it needs to run is a WebAssembly runtime (wasmtime or Node), and the only thing it needs to be rebuilt is itself plus a seed module that is committed in `seed/`.

There is no LLVM, no binaryen, no `wat2wasm`, no third party code generator. The lexer, parser, type checker, the decimal to double conversion and the encoder that writes every byte of the module are in `compiler/`, 7,837 lines of D in 9 files (the parts are concatenated into `compiler/dwc.dw` by `tools/build.sh`).

## Where the seed came from

The seed. Versions 0.1 to 0.5 of this project (then called dwasm-rs) had their compiler written in Rust. In 0.5.0 that Rust compiler built the D compiler for the first time. The module it produced is committed as `seed/dwc-0.5.0.wasm` (17,852 bytes, sha256 `bcf21b0151a050a3ef02e1c09b5a1db1ab84f21d4dca720f35774a64e87f6337`), and 0.6.0 is built from it. The restored public history contains only the current D/WebAssembly tree; the older Rust compiler sources and `v0.4.0-rust` / `v0.5.0-rust` tags are not present in this replacement repository. `seed/SEED.md` documents the preserved seed, not a complete historical lineage.

## Bootstrap

`python3 tools/bootstrap.py` (or `make bootstrap`) runs the chain, under wasmtime and then under Node:

1. Stage 1: the seed compiles `compiler/dwc.dw`.
2. Stage 2: stage 1 compiles it again.
3. Stage 3: stage 2 compiles it again.

Stage 2 and stage 3 are the same bytes on both hosts. Stage 1 and stage 2 are the same bytes too, which means the 0.6.0 compiler, with f64 added, produces the same output as the seed for its own source. That check is the only reason this README says the compiler is self hosted. The result is written to `dist/dwc.wasm`.

## What the language is

`i32`, `i64` and `f64`; functions with typed parameters; `let`, `if`/`else`, `while`, `return`, `print`; short circuit `&&` and `||`; casts written as `i64(x)` and `f64(x)`; wrapping integer arithmetic, truncating division and a trap on division by zero. For the compiler's own needs the language has `const NAME = 12;`, `memory 256;`, string literals, `load8`/`load32`/`load64`, `store8`/`store32`/`store64`, `band`, `bor`, `bxor`, `shl`, `shru`, `memcopy`, `memfill`, `read_in`, `write_out` and `trap`.

`f64` arrives in this release. A literal such as `0.1` is converted to the nearest double with ties to even, by exact arithmetic: the digits are held as a decimal number of up to 800 digits and shifted by powers of two until a 53 bit mantissa falls out. It uses integers only, so the seed, which has no floating point, can still build the compiler. `%` on `f64` is rejected, because the reference compiler has no instruction for it.

## Why it is small and quick under wasm

- Everything lives in linear memory at fixed addresses, written down at the top of `compiler/src/00_layout.dw`: the source, a syntax tree of 32 byte nodes in an arena, the environment stack, two open addressing hash tables (functions and constants) and the output buffers. There is no allocator and no free.
- The module is 78,650 bytes today (24,739 gzipped). This section was written at 0.9, when it was 25,540 bytes, and the point it makes has held at every size since: the runtime has to compile the module to machine code on every plain `wasmtime run`, and that is where the compiler beats the Rust build of 0.4.0 end to end, 141,234 bytes of module against 25,540 then.
- Lexing is table driven: a 256 entry class table and a punctuation table, copied to fixed addresses at start, and keyword matching by length and first byte. The tables are not behind a function call on the hot path.
- Names are spans into the source. Comparing two names checks the length and the first byte before the rest.
- The checker numbers local slots and writes the resolved function or built in on each call node, so the emitter does no lookups.
- The hot path of the lexer and parser makes fewer calls: the token setters and accessors are written out in place.

## What 0.9 changes

0.8 gave up speed for depth: it was about 9 percent slower than 0.6.0 end to end. 0.9 keeps the work stacks, the depth guarantee and the byte for byte output, and takes the speed back. It was found by sampling the compiler with wasmtime's guest profiler (`wasmtime run --profile=guest`) on the 250 KB input and cutting what showed up:

- an expression that is one plain operand, or a binary operator with plain operands, is answered without pushing a frame (parser and checker), in the same order as the frames would, so error messages are unchanged;
- the built-in table is walked once at start-up and compared by length and first byte, instead of a string compare against every record for every call;
- the leaf test and the type read are inline comparisons instead of calls; the leaf kinds are the node kinds below 5;
- a table gives the level and operator for a token; the lexer no longer divides per digit for numbers under 19 digits; and names are compared four bytes at a time;
- emitter instructions for constants, locals and calls are written with one bounds check;
- no hash lookup of a name for consts when the program declares none (this input declares none, so it gains there and a program with consts does not).

Measured, 201 interleaved rounds of three builds on the 250 KB input, wasmtime 27.0.0 (`bench/ab.py 201`), medians:

| | total | startup | marginal | total, precompiled |
|---|---:|---:|---:|---:|
| dwasm 0.9 | 4.51 ms | 1.98 ms | 2.53 ms | 4.20 ms |
| dwasm 0.6.0 (host stack) | 4.72 ms | 2.12 ms | 2.60 ms | 4.25 ms |
| dwasm 0.8.0 | 5.36 ms | 2.11 ms | 3.25 ms | 4.93 ms |

So 0.9 is back at 0.6.0: about 3 percent less on the compile work and 1 percent less precompiled, a few percent less end to end, which is inside the noise between runs on this machine. I count it as a tie with 0.6.0 and about 15 percent faster than 0.8.0. The absolute figures in this table are lower than the ones further down because the machine was quieter during this run; compare rows within a table, not between tables. `bench/run_bench.py 61` ranks the same builds slightly differently (0.9 about 2 percent behind 0.6.0 end to end, 5.43 against 5.31 ms), which is the other reason I call it a tie rather than a win. Most of the remaining time is not in the compiler: about a third of the profile is reading the input through wasmtime's stdin.

The module is 25,540 bytes (9,809 gzipped), 2,078 bytes bigger than 0.8 because of the inlined paths. Checks are unchanged and pass: stage2 equals stage3 under wasmtime and Node, 15 examples and the large input byte identical to the Python reference, 45 rejected programs, `verify/depth.py` at 100, 10,000 and 100,000 levels, 800 fuzz programs.

## What other tools do with deep nesting

Because the question is whether a depth limit is a weakness, the same test was run on the other tools: one expression nested 100, 10,000 and 100,000 levels, written in each tool's own syntax (folded `(i32.add (i32.const 1) ...)` for the WebAssembly text tools, `(1 + (1 + ... 1))` for AssemblyScript and MoonBit), with default settings and nothing tuned. `bench/deep_others.py` regenerates it. Node v22.23.5, Linux x86_64.

| tool | 100 | 10,000 | 100,000 |
|---|---|---|---|
| dwasm 0.9 (wasmtime, Node; Chrome 157 and wasmer 1.1.0 for 0.8) | compiles | compiles | compiles |
| wasm-tools 1.219.1 `parse` | compiles | compiles | compiles (300,038 byte module, passes `wasm-tools validate`) |
| wat2wasm 1.0.36 | compiles | compiles | segmentation fault (first seen between 12,000 and 15,000 levels) |
| wabt.js 1.0.39 | compiles | fails: `memory access out of bounds` | fails, same message |
| binaryen.js 131.0.0-nightly.20260721, `parseText` | compiles | fails: `Maximum call stack size exceeded` | fails, same message |
| AssemblyScript 0.28.21 `asc -O0` | compiles (1,000 too) | fails: JavaScript stack error in the parser (already at 2,000) | fails, same |
| MoonBit `moonc` v0.10.19+97801ee1b, `check` only | compiles (3,000 too) | fails: exit status 7, a Node `ENOTDIR` rename error, no output | fails, same |

Nothing timed out. This is one shape of deep input, run with default stacks; a raised stack size could move some of these limits, and I did not try. MoonBit was run through its front end only (`moonc check`), not a full build. The table says that some mainstream tools stop between a few thousand and ten thousand levels of nesting on the default setup, and that wasm-tools does not; it does not say these programs are common, and real programs rarely nest this deep. The dwasm 0.9 row rests on `verify/depth.py` (wasmtime and Node, seven shapes, byte identical to the Python reference and accepted by `wasm-tools validate`). Chrome 157 and wasmer 1.1.0 were run by hand on the 0.8 build and not repeated on 0.9.

## What 0.8 changes

- There is no nesting limit except memory. The parser, the checker and the emitter used to call themselves, so a deep enough program (10,000 nested brackets in 0.6.0) made the module trap with "call stack exhausted", and the call stack limit differs in every runtime, so the same input could compile on one host and trap on another. The 0.7.0 tag capped nesting at 200 as a stopgap. 0.8 removes the cap: each stage keeps its own stack in linear memory, 16 MiB of it, 32 bytes per frame. A program past the memory limit is refused with a message (`the program nests deeper than this compiler can hold`, `the program is too large for this compiler`), the same message on every host.
- `verify/depth.py` builds seven shapes (brackets, a chain of `+`, unary signs, casts, call arguments, nested blocks, an else if chain) at 100, 10,000 and 100,000 levels. All 21 compile, and the module is the same bytes under wasmtime and Node, the same bytes as the Python reference compiler, and accepted by `wasm-tools validate`. Chrome 157 (all 21) and wasmer 1.1.0 (the seven 100,000 level inputs) were run once by hand and gave the same sha256 as wasmtime. One million nested brackets is refused with the message above.
- A bug that was in 0.6.0: a function that returns a value and ends in an if that returns on both sides produced a module that `wasm-tools validate` refuses ("expected i32 but nothing on stack"). None of the earlier examples had that shape. The compiler now writes `unreachable` before the final `end` of such a function, the Python reference does the same, `examples/branches.dw` covers it, and `verify/check.py` now validates every module it builds.
- Source under 4 MiB, a syntax tree of 24 MiB (786,432 nodes of 32 bytes) and 923 pages of memory, laid out in `compiler/src/00_layout.dw`. The module is 43,996 bytes (15,516 gzipped).

## What 0.7 added

- Every error prints the source line and a caret under the column. `verify/diag.py` checks all 45 reject programs for position, line and caret.
- A browser page in `web/`: `index.html`, `dwasm.js` (a WASI shim of about 60 lines) and a copy of `dwc.wasm`. It compiles and runs D in the page with no backend. Serve the folder with any static file server; Chrome blocks `fetch` from `file://`.
- The compiler imports two functions and nothing else: `wasi_snapshot_preview1.fd_read` and `fd_write`. `verify/sandbox.mjs` instantiates it with an import object holding only those two, and shows that a module asking for anything else fails to link. This says nothing about the programs it compiles.

Measured for 0.7 (one machine, medians, interleaved, 41 runs where timed):

| | result |
|---|---|
| Same 15 inputs through wasmtime 27.0.0, Node 22.23.5, wasmer 1.1.0 and Chrome 157 | identical sha256 on all four |
| 250 KB input in Chrome 157, dwasm vs wabt.js 1.0.39 (WebAssembly text of the same program), 41 runs each | 0.7 build: 3.8 against 10.0 ms; 0.8 build, two runs on a busier machine: 4.8 against 15.8 ms and 5.1 against 16.8 ms |
| Download size: dwc.wasm gzipped vs wabt.js `index.js` gzipped | 9.6 KB against 218,419 bytes |
| MoonBit compiler wasm 0.10.19, for context, not compiled against | 5,525,140 bytes (1,203,008 gzipped) |

The two Chrome inputs are the same program in two syntaxes and the output sizes differ a little (84,409 and 83,866 bytes), so the work is alike but the bytes are not. dwasm compiles a much smaller language than any tool named here.

Tried and not built: a snapshot for startup, and an incremental compile. In Node 22.23.5 instantiating the module takes 0.043 ms and compiling a one line program 0.037 ms, so there is nothing to snapshot. The 250 KB input takes about 15 microseconds per KB, so a full recompile of a 5 KB file is under 0.1 ms.

## What was measured

All numbers are from `python3 bench/run_bench.py 61` on one machine: wasmtime 27.0.0, Node v22.23.5, wat2wasm 1.0.36, wasm-tools 1.219.1, AssemblyScript 0.28.21, Linux x86_64. Each round runs every contender once in a rotating order, so drift in machine load lands on all of them alike. Median over 61 rounds (fewer for AssemblyScript). Each contender is also run on a one line program; the difference is the marginal cost. Every output module is checked with `wasm-tools validate`. The input is a generated D program of 250,064 bytes with 301 functions, producing an 84,409 byte module, and the output of dwasm is byte identical to the Python reference compiler.

**Track A, the same job.** The same D source through different builds of this compiler.

| | total | startup | marginal |
|---|---:|---:|---:|
| dwasm 0.9, wasmtime | 5.43 ms | 2.42 ms | 3.01 ms |
| dwasm 0.8.0 (first work stack build), wasmtime | 6.58 ms | 2.72 ms | 3.86 ms |
| dwasm 0.6.0 (nesting limited by the host stack), wasmtime | 5.31 ms | 2.42 ms | 2.89 ms |
| dwasm 0.4.0 (the Rust build), wasmtime | 5.86 ms | 3.21 ms | 2.65 ms |
| dwasm 0.9, wasmtime, precompiled | 4.66 ms | 1.91 ms | 2.74 ms |
| dwasm 0.4.0 (the Rust build), wasmtime, precompiled | 4.42 ms | 1.91 ms | 2.51 ms |
| dwasm 0.9, Node | 27.68 ms | 19.42 ms | 8.26 ms |

Read it plainly. In this run 0.9 is about 2 percent behind 0.6.0 end to end and 4 percent behind on the marginal cost, and the dedicated three way comparison under 0.9 above has it about 3 percent ahead; I take that as a tie. It is about 17 percent faster than 0.8.0 end to end, and 7 percent faster than the Rust build of 0.4.0 end to end (a smaller module to compile), but 13 percent slower than it on the compile work (3.01 against 2.65 ms) and 5 percent slower precompiled. Absolute times are lower than in the 0.8 README because this machine was quicker on the day; compare within the table. The Node figure is for the whole process including starting Node.

**Track B, context only.** Other toolchains, which read other languages. wat2wasm and wasm-tools read an equivalent 821,672 byte WebAssembly text file; asc reads an equivalent AssemblyScript program. They show what each tool costs for a module of this size, not who parses D faster.

| | total | startup | marginal | output |
|---|---:|---:|---:|---:|
| wat2wasm (wabt) | 8.79 ms | 0.94 ms | 7.84 ms | 83,866 bytes |
| wasm-tools parse | 8.48 ms | 1.08 ms | 7.40 ms | 91,341 bytes |
| AssemblyScript asc -O0 | 772.50 ms | 592.68 ms | 179.81 ms | 84,170 bytes |
| AssemblyScript asc -O1 | 1,420.12 ms | 601.58 ms | 818.54 ms | 59,835 bytes |
| Python reference, in process | 207.69 ms | | | 84,409 bytes |

Against these, dwasm 0.9 under `wasmtime run` is about 1.6 times quicker end to end than wat2wasm and than wasm-tools on this job. The wasm-tools and wat2wasm numbers include almost no startup because they are native programs, while dwasm's include the runtime compiling the module. Those tools do much more than this one (a full text format, validation, a much larger language), and asc compiles a general purpose language with a garbage collector, so a small single purpose compiler being quicker is expected and is not a ranking of the tools.

I am not claiming this is the fastest compiler of its kind. Differences under about 5 percent are ties on this machine.

## What was tried and did not help

- Replacing the small `memory.copy` and `memory.fill` calls (a 32 byte token copy, a 32 byte node clear) with word moves was 1 to 4 percent faster, so bulk memory helps for large buffer copies and not for tiny moves. The compiler uses word moves there.
- Moving the class and punctuation tables to fixed addresses and writing out the token helpers in place took the marginal cost from 5.38 to 5.09 ms in an interleaved A/B (201 rounds). That is a 5 percent change and I report it as small.
- A V8 profile (Node, 200 compiles) put the lexer at 17 percent of the time and the node allocator at 11 percent, which is page faults on fresh memory: the 250 KB input costs about 600 minor faults more than a one line program. A smaller node would cut part of that. It is not done.
- `wasm-opt` -O2, -O3 and -Os (measured in 0.4) shrink the module by about 11 percent with no change in speed, and `-Oz` produced a broken module. It is not part of the build.

## How it is checked

- `python3 verify/check.py`: 14 example programs, including `floats.dw` and `mixed.dw`, and the 250 KB input are compiled by the compiler in D and by the independent Python reference in `reference/`. The modules must be byte identical. Each module is then run under wasmtime and its output compared with the reference interpreter.
- `python3 verify/floatlit.py`: programs full of f64 literals compared against Python's `float()`, which is correctly rounded. The literals are random decimals, exact midpoints between neighbouring doubles (the ties) and a step either side of them, subnormals, values at the overflow edge, digit strings of 900 digits, and values far below the smallest subnormal. 24,000 literals over several seeds, all identical. A deliberately broken tie rule makes the test fail, so it does catch rounding errors.
- `python3 verify/typecheck.py` (and `--node`): 45 programs that must be rejected with a named message and 14 that must be accepted, validated with wasm-tools and run. 14 of them are about `f64`.
- `python3 verify/fuzz.py SEED COUNT`: random programs, 40 percent of them f64 programs, compiled by the compiler in D and by the reference. Byte identical, 400 programs per seed, several seeds.
- The fixpoint, stage 2 equal to stage 3, under wasmtime and Node (`tools/bootstrap.py`).

Byte identity with the reference is evidence about the implementation. The two compilers have one author, so a shared misreading of the WebAssembly specification would survive it. No run against the official specification test suite has been done.

## What it does not do

- No arrays, structs, generics, modules, closures or globals, no `for`, `break` or `continue`. `f64` locals, parameters, literals, casts, arithmetic and comparisons only; `print` takes `i32` and `i64`.
- No exponent in float literals (`1e5`): the language has digits, a dot and digits.
- The only optimisation is integer constant folding (0.21), and only for expressions made of literals. There is no dead code removal and no algebraic rewriting; an identity rewrite was tried and dropped (see the end of this file). The rest of the generated code is a direct translation.
- A source up to 4 MiB, about 786,000 syntax nodes and 30,000 functions. Past that it stops with an error. Errors are printed to standard output as `line:col: message`, and the module then traps, because the language has no standard error. A rejected program exits 1: the compiler calls `proc_exit(1)` from WASI after printing the diagnostic, under every host, and the Python compiler exits 1 too. That third import could not be added the obvious way, because the fixed seed at the start of the bootstrap rejects any built-in name it does not know, so the bootstrap is staged: the one line that calls the new built-in carries its own stage-1 replacement and `tools/bootstrap.py` swaps exactly that line when it builds stage 1.
- An integer literal larger than i64 reads as 0. This is inherited behaviour, not a feature.
- Under Node the compiler needs the host in `host/run_stdio.mjs`. Plain Node WASI can return a short read or a partial write on a pipe, and the compiler stops at the first empty read, so the host retries. I found this while benchmarking: with the unpatched host, the large input through a pipe gave a truncated module in 46 of 60 runs. Reading a file on standard input was not affected.
- Nesting is limited by memory only (see 0.8 above).

`docs/limits.md` has the longer list.

## Layout

- `compiler/` the compiler in D. `src/` holds the parts, `dwc.dw` is them joined by `tools/build.sh`.
- `seed/` the committed seed module and `SEED.md`.
- `dist/dwc.wasm` the compiler built by the bootstrap.
- `tools/` the bootstrap, the build script and the two table and helper generators.
- `reference/` the Python reference compiler, used only to check the output.
- `verify/`, `bench/`, `host/`, `examples/`, `docs/`.

## Building and running

```sh
make bootstrap                      # seed -> stage 1 -> 2 -> 3, writes dist/dwc.wasm
make verify                         # examples, floats, type checker suite, fuzz
make bench-setup && make bench      # the benchmark above (needs npm for AssemblyScript)

wasmtime run dist/dwc.wasm < examples/fizzbuzz.dw > fizzbuzz.wasm
wasmtime run fizzbuzz.wasm
node host/run_stdio.mjs dist/dwc.wasm < examples/floats.dw > floats.wasm
```

It needs Python 3, wasmtime and, for the checks, wasm-tools. `tools/gen_helpers.py` and `tools/gen_tables.py` regenerate `compiler/src/10_helpers.dw` and `06_tables.dw`; they are only needed if those change.

## Licence

MIT. Mohamed Salahy, Salahy@tutanota.com.

## What 0.10 adds: export fn

`export fn name(...) { ... }` makes a function callable by the host. The export section is `_start`, `memory`, then user exports in source order. `_start` and `memory` are reserved names. At most 4096 exports. `examples/exports.dw` is checked byte for byte against the Python reference, and `verify/exports.mjs` calls `square(9)` and `hypot2(3n,4n)` from Node. The fuzz generator does not emit exports yet.

Measured (bench/ab.py, interleaved, 201 rounds): precompiled compile time is equal to 0.9.0 (6.68 vs 6.68 ms total). Plain wasm startup is 0.1 to 0.6 ms slower across runs; I did not find the cause. dwc.wasm is 25,955 bytes (9,967 gzipped), up from 25,540.

## What 0.11 adds: verifiable compilation

`make prove` verifies the committed seed SHA-256, builds the current compiler from it in three stages on wasmtime and Node, checks that stage 2 equals stage 3 and that the result matches `dist/dwc.wasm`, then runs `make ddc` to compare the independent Python compiler's output. The historical Rust source is not required. [docs/VERIFY.md](docs/VERIFY.md) lists the exact checks and their limits.

The following results describe the 0.11 verification run:

- The Rust compiler from the git tag `v0.5.0-rust`, built with cargo (rustc 1.100.1), compiles the 0.5.0 D compiler. The result is the committed seed, 17,852 bytes, sha256 `bcf21b01...87f6337`.
- The seed compiles the current compiler in three stages on wasmtime 27.0.0 and on Node v22.23.5. Stage 2 equals stage 3, the hosts agree, and the result is `dist/dwc.wasm` (25,955 bytes, sha256 `01355c32...3b98b41`).
- `sh verify/recipe.sh file.dw` compiles with wasmtime, Node and the wasmer engine (Python embedding 1.1.0) and compares the sha256 of the output. For `examples/exports.dw` all three give `538ce855...2c2022`.
- `web/index.html` shows the sha256 of the source, the output and the compiler. In headless Chrome 157 the page gave the same output hash as wasmtime and Node for its default program. Compile time there: 0.55 to 0.80 ms mean per compile (3 runs of 101, 249 character program, timer rounded to 0.1 ms).
- `node verify/hostile.mjs` gives the compiler ten hostile inputs (file open, a path in a string, import syntax, 2 MB of random bytes, NUL bytes, a million nested parentheses and blocks, 20,000 functions, a 10 MB identifier) with only `fd_read` and `fd_write` available. It never made another host call, never got past its two streams, and every module it produced passed `wasm-tools validate` 1.219.1 and imported only those two functions.

What this does not prove: the Rust toolchain, the OS, the runtimes, the hash tool and the browser are trusted. It is not diverse double-compiling (Wheeler, https://dwheeler.com/trusting-trust/): both routes start at one Rust source, and the Python reference cannot compile the compiler. A wasm seed is also not new: Zig has shipped `zig1.wasm` as its bootstrap seed since 2022 (https://ziglang.org/news/goodbye-cpp/), and the Bootstrappable Builds project works on source bootstraps from a tiny binary (https://bootstrappable.org/). See `docs/VERIFY.md`.

## What 0.12 adds: a second compiler that builds the compiler

The Python compiler in `reference/` now accepts the whole language the D compiler is written in: string literals, `const`, `memory`, the memory, bit and I/O built-ins and `read_in`. `make ddc` (about 1 s):

- the Python compiler (no WebAssembly, no D) compiles `compiler/dwc.dw` to 25,955 bytes, sha256 `01355c32...3b98b41`;
- that module, run on wasmtime and on Node, compiles `compiler/dwc.dw` to the same bytes;
- both equal `dist/dwc.wasm`, which the seed chain built;
- the Python compiler also turns the 0.5.0 compiler source into the seed, byte for byte, as the Rust compiler does. Rust, Python and the D chain all agree on the seed.

This is diverse double-compiling in Wheeler's sense for the compiler stage (https://dwheeler.com/trusting-trust/): two compilers in different languages, built separately, give identical bytes. Limits: the same author wrote both and the D compiler was built to match the Python one's output, so they share a language definition and design choices. A shared mistake in the definition would not show up. Python (CPython) is trusted. The Python compiler does not report the same diagnostics as the D compiler for the added features; only valid programs are compared.

## What 0.13 adds: a specification and a conformance suite

- `docs/SPEC.md` states the language: lexical rules, grammar, typing rules, semantics, the error model, and its known gaps. It was written from the two compilers, so it describes them; no one outside has reviewed it.
- `conformance/` is a suite any compiler can run: `python3 conformance/run.py "COMMAND"`, where COMMAND reads source on stdin and writes a module on stdout (or exits non-zero to reject). It has 67 programs that must compile, validate (wasm-tools 1.219.1), run on wasmtime 27.0.0 and print exactly the stored output, with traps required where the file says so, and 66 that must be rejected. Expected outputs were written by hand from the specification, not copied from a compiler.
- Both compilers pass: the D compiler on wasmtime and on Node, and the Python compiler. Writing the suite found real differences, now fixed: the Python compiler accepted a function named like a built-in, a repeated `const` and `%` on f64. It also pinned down a language wart, documented in the specification: `7 && 9` is 9 and `0 || 5` is 5, not 0 or 1.
- `python3 conformance/mutate.py` breaks a copy of the Python compiler in 18 ways (wrong opcode, wrong comparison, wrong escape, a dropped check, a wrong stdin descriptor, and others). The suite fails on 18 of 18. Two survived the first draft of the suite, and tests were added for them, so this number is for a suite that was tuned against these mutations. It says little about mutations nobody thought of.

### How to break this

```
make verify                                   # everything below, in order
make prove                                    # Rust tag -> seed -> dwc.wasm, and the Python compiler, hashes printed
python3 tools/ddc.py                          # Python compiler vs D compiler on the compiler itself
sh verify/recipe.sh yourfile.dw               # same hash on wasmtime, Node and wasmer engine?
python3 verify/fuzz.py 7 2000                 # a new fuzz seed, 2000 programs, D vs Python byte for byte
python3 conformance/run.py "your-compiler"    # does yours agree?
node verify/hostile.mjs                       # hostile input
```

A mismatch in any of these is a bug to report. What is not covered: the fuzzer makes valid expression programs only, no statements with memory, no strings.

## What 0.14 adds: a validator written in D, in the same sandbox

`validator/wv.dw` (505 lines of D) is a WebAssembly validator, compiled by `dwc` to a 6,859 byte module. It reads a module on standard input and prints `ok`, or a message and traps. The browser page now compiles, validates with `wv.wasm` and only then runs the program, all in the page: compile, validate and run share one sandbox with no server. In the page, the validator checks the 429 byte default program in 0.22 ms mean (batch of 101, headless Chrome 157); it also shows the sha256 of the source, the output, the compiler and the validator.

What `wv` covers: only the subset the compiler can emit: function imports, one memory, `i32`, `i64`, `f64`, the control instructions the compiler uses, loads and stores, arithmetic, comparisons, conversions, `memory.copy`, `memory.fill`, and the type, import, function, memory, export, code and data sections. Anything else is rejected as outside the subset, so a rejection is not a claim that a module is invalid, and it is not a general validator.

Evidence (`python3 validator/check.py`, part of `make verify`):
- It says `ok` for all 86 modules the compilers produce here (the conformance and example programs, `dist/dwc.wasm`, the seed, and `wv.wasm` itself).
- Differential test against wasm-tools 1.219.1 on mutated modules (byte change, deletion, insertion, swap, truncation): seeds 1, 2 and 3 with 1,500 mutants each. wv never said `ok` where wasm-tools said invalid. It rejected 11 to 18 of each 1,500 that wasm-tools accepts (the subset). The first run found 7 unsound results out of 600, all from missing UTF-8 checking on names; that is fixed.
- Random mutation mostly breaks the structure of the module, so I added a bias: 60 percent of byte changes, deletions and insertions land inside the code section. Seeds 11 and 12, 2,500 mutants each: 0 cases where wv accepts and wasm-tools rejects, 18 and 19 where wv is stricter. About 10 percent of mutants stay valid in both, so the typing rules do get exercised, but I did not measure which rules.


## 0.15: reproducible benchmarks

Method, versions and raw data are in `docs/BENCHMARKS.md` and `bench/raw/`. `bench/report.py` renders tables from raw samples.

- Clean-setup rerun: a fresh `git archive` copy of the tree, 41 and 61 rounds (`bench/raw/clean41.json`, `bench/raw/clean61.json`), gave dwasm 14.38 and 14.70 ms end to end against 14.91 ms in the 31 round run in the working tree. The three runs agree within 4 percent. Every table in `docs/BENCHMARKS.md` is checked against its raw samples by `bench/check_numbers.py`.
- Two claims above did not survive. First, 0.9 against 0.6.0: in an interleaved A/B (25 rounds) the current build is about 9 percent behind 0.6.0 as a plain module (14.67 against 13.42 ms), all of it startup, and tied when precompiled (12.25 against 12.25 ms). Second, "about 1.6 times quicker than wasm-tools": on this slower machine it is 1.26 times (18.5 against 14.7 ms), because the native tools slowed down less than a runtime that compiles the module first. Read both as machine dependent. Absolute times in this section are about 3 times the earlier ones; compare within a table only.
- How to break it: `python3 bench/run_bench.py 61 bench/raw/mine.json && python3 bench/check_numbers.py bench/raw/mine.json docs/BENCHMARKS.md`. If your ratios differ from mine, the raw JSON holds every sample, the CPU model and the load average.


## 0.16: globals

`global NAME: i32 = 5;` declares a mutable module-scope variable (i32 or i64, constant initial value). Functions read and assign it; a local or parameter of the same name hides it. It is declared in both compilers, emitted as a WebAssembly global section, and added to the spec (`docs/SPEC.md`, Globals).

Measured:
- Stage 2 equals stage 3 under wasmtime and Node; dwc.wasm is 26,900 bytes (was 25,955).
- Conformance: 74 accept and 78 reject cases (7 and 12 new), both compilers 0 failures. Conformance mutation check: 6 new mutations of the Python compiler, all killed. I wrote those mutations after the cases, knowing them, so they show the cases are not empty, not that they are complete.
- Fuzz: a new generator of programs with globals (declaration before, between and after the functions, parameters and locals shadowing globals). Seeds 1, 2 (400 programs) and 21, 22 (1,500 each): D and Python modules byte identical, and 983 global programs run under wasmtime agree with the independent Python interpreter on output and on trapping.
- The interpreter check found a real disagreement: `reference/dwasm/interp.py` normalised `&&` and `||` to 0 or 1, while the specification and both compilers return the right operand. I fixed the interpreter to follow the specification, not the other way round.

The validator `wv` was extended to the global section and `global.get` and `global.set` (type, mutability and initialiser checks); `validator/diff.py` repeats global modules six times in its seed list so they are mutated more often. New differential runs, seeds 41 and 42 with 2,500 mutants each: wv accepted 0 modules that wasm-tools rejects, and rejected 19 and 24 that wasm-tools accepts. Hand-made global breakages (immutable global.set, type flip, initialiser opcode flip) are rejected by both.

Limits: no f64 globals, no initialiser expressions, no arrays or structs yet. The interpreter does not model memory, so global programs that use `load32` and friends are compared only between the two compilers.

How to break it: `python3 verify/fuzz.py 31 3000`, `python3 conformance/run.py "wasmtime run dist/dwc.wasm"`, and write a program that mixes a global with a same-named parameter.


## 0.17: arrays with checked indexing

`array a: i32[100];` declares a zero initialised array in linear memory; `a[i]` reads and `a[i] = v;` writes. An index outside 0..N-1 traps: the bound is checked by a small helper function (`abounds`, an unsigned compare) that the module carries only when the program uses an array. `i32` and `i64` elements; no `f64` arrays, no arrays as values, no slices. Specified in `docs/SPEC.md` (Arrays).

Measured:
- Stage 2 equals stage 3 under wasmtime and Node; `dwc.wasm` is 28,826 bytes.
- Conformance: 88 accept and 98 reject cases, 0 failures on both compilers (traps for out of range and negative indexes are required cases).
- Mutation check of the Python compiler: 10 new mutations. The first run left 4 alive, which showed real gaps (no test used an `i64` array with more than one element, no test of the upper size limit alone, and an index type check that only one test covered). I added three cases and all 10 are killed, except that I removed one mutation, the 8 byte alignment of the array base, because a program cannot observe where an array lives, so it is an equivalent mutant. The cases were added after seeing the survivors, so this is tuning to the check, not independent evidence.
- Fuzz: a new generator of array programs (several arrays, `i64` elements, optional extra pages, a global, indexes mostly in range and sometimes not). Seeds 1, 2 (400), 51, 52, 53, 54, 55 (800 to 1,500 programs each): D and Python modules byte identical, and 300 to 560 global or array programs per run agree with the independent Python interpreter on output and on trapping. About 40 percent of the generated array programs run to the end; the rest trap early (some on purpose with an out of range index, some on division by zero), so the later statements of those are not exercised.
- Validator `wv` accepts all 107 modules the compilers produce. Differential runs against wasm-tools 1.219.1, seeds 61 to 66 (2,500 mutants each): after the fix below, 0 modules accepted by wv and rejected by wasm-tools.

Adversarial finding in the 0.14 validator: seed 61 found one module that `wv` accepted and wasm-tools rejected ("integer too large", an `i64.const` of 10 bytes whose last byte had the wrong sign bits). That was a bug in 0.14, not in the arrays: `wv` checked the length of a signed LEB128 number but not the unused bits of its last byte. I fixed `wv` (the unused bits must repeat the sign bit) and re-ran the six seeds. The 0.14 claim of 0 unsound results in 5 seeds was true of the seeds I ran and not of the validator.

Limits: the interpreter is a reference for these checks, not a proof. I did not re-run the Chrome page check in this milestone (the page loads the refreshed `web/dwc.wasm` and `web/wv.wasm`, which are not browser tested yet).

How to break it: `python3 verify/fuzz.py 71 3000`, `python3 validator/diff.py 71 2500`, `python3 conformance/mutate.py`, and try an array of 16,777,216 elements with `memory 4096`, or an index computed from an `i64` cast.

## 0.18: import fn (host functions) and the Chrome check

`import fn inc(x: i32) -> i32;` declares a function the host provides, from the module `env` under the same name. It is called like any function, may be declared before or after its uses, and shares the function namespace (not a built-in, not `main`, not declared twice, cannot be exported). In the module the imports come after `fd_write` and `fd_read`, so every function index shifts; both compilers do this the same way (docs/SPEC.md, "Imports"). `host/env.wat` is a small host with six functions (a counter and a few pure ones) that the conformance suite and the fuzzer preload with `wasmtime run --preload env=host/env.wasm`; the browser page has the same six in `web/dwasm.js`.

Measured:
- Stage 2 equals stage 3 under wasmtime and Node; `dwc.wasm` is 29,431 bytes. `make verify` rc 0.
- Conformance: 95 accept and 117 reject cases, 0 failures on both compilers.
- Mutation check of the Python compiler: 7 new mutations, all killed. The cases were written before the mutations, but I chose the mutations knowing the cases. One more mutation I wrote (marking an import as exported) was an equivalent mutant, because that code path never reads the flag, and I dropped it.
- Fuzz: a new generator of programs that call imports (declarations before, between and after the functions, nested calls, void imports, `read_in` is covered by a conformance case). Seeds 1, 2 (300 to 400), 51 to 55 (1,500 each): D and Python byte identical, and the independent interpreter agrees with wasmtime on output and traps for every global, array or import program (about 620 to 650 per 1,500).
- `validator/diff.py`, seeds 71 to 74 (2,000 to 2,500 mutants): 0 modules accepted by wv and rejected by wasm-tools 1.219.1.
- Chrome 157 (`python3 verify/chrome.py`, new): the page compiles all 111 conformance and example programs, wv accepts each module, and each has the same sha256 as the Python reference; the 7 programs with imports also run in the page with the JS host and print the expected output. This also closes the gap I disclosed in 0.16 and 0.17: the page was not browser tested for globals and arrays until now. The check itself was tried against a deliberately broken host (`inc` adding 2) and reported 4 differences. Headless Chrome sometimes exits before the page reports, so the script runs it again, up to 4 times.

Adversarial finding: `verify/imports_many.py` (14,000 imports and more) found a real bug in my D compiler. The print helpers had their call index patched into the code as one byte, which was fine while there were at most 2 imports and broke at 127 or more (the module did not validate and differed from the Python reference). I fixed the helper copy to write the index as LEB128 and adjust the size prefix. The small cases never reached it. The test is in `make verify`.

Limits: the interpreter knows only the six `env` functions of `host/env.wat`. Strings are still only the `i32` address of a literal, so a host function cannot receive a length with a string. An import with the wrong signature for the host fails when the module is instantiated, not at compile time; that is a host problem, not something this compiler can check. wasmtime's `--preload` and the Node and Chrome hosts are the only hosts I ran.

How to break it: `python3 verify/imports_many.py`, `python3 verify/fuzz.py 81 3000`, `python3 verify/chrome.py`, and write a program that imports a function with the name of a `const`, a global or an array. Both compilers accept it today (functions have their own namespace, as they did before imports) and I checked that they agree on three such programs; I did not decide whether that should be an error.

## 0.19: a write-up

`docs/PAPER.md` is a project report in paper form: background and prior art (Wheeler's diverse double compiling, Bootstrappable Builds, Zig's wasm seed), the design, the bootstrap chain, a table of what each check shows and cannot show, results, the places where our own claims were wrong, and limits. It is generated: `docs/PAPER.md.in` holds the text with placeholders and `python3 tools/make_paper.py` (or `make paper`) fills every number from the tree (artifact sizes, test file counts, the raw benchmark samples) and fails if a placeholder is left. It is not peer reviewed and has one author.

Adversarial pass: I read every sentence against the data. Two things changed. The first draft listed "the first claim of reproducibility was not DDC" as a wrong claim; the README had said from the start that the seed route is not DDC, so it is now a stated limit, not a correction. The abstract said "four contradicted claims" while two of the five items were bugs; it now says three claims and two bugs (the list has four items after the merge). Also `docs/VERIFY.md` still said the Python compiler could not compile the compiler, which stopped being true in 0.12; fixed. The AssemblyScript figure comes from the 31 round run with 8 samples, and the paper says so.

How to break it: `python3 tools/make_paper.py` after changing a raw file or a test count, and check that the text follows; find a number in `docs/PAPER.md` that is not produced by the script.

## 0.20: structs

```
struct P { x: i32, y: i64 }
static p: P;
fn main() { p.x = 3; print(p.x); }
```

A struct has one or more `i32` or `i64` fields. `static p: P;` declares one zero-initialised instance. There are no struct values, no arrays of structs and no `f64` fields. It is sugar: each field becomes a one-element array named `p.x`, and `p.x` means `p.x[0]`. The cost of that choice is that every field access goes through the checked-index helper, and the check always passes. I did not try to remove it.

Measured: the conformance suite is 103 accept and 141 reject cases with 0 failures on both compilers. `verify/fuzz.py` seeds 1, 2, 51, 61, 62 and 63 produce byte-identical output on the D and Python compilers (about 1,460 to 1,470 programs per 1,500-program seed, the rest rejected by both), and 760 to 808 of the programs in each of seeds 61 to 63 that use globals, arrays, imports or structs also agree with the interpreter. `verify/chrome.py` (Chrome 157.0.8103.78) compiled and validated 119 programs in the page with 0 differences. The compiler is 31,224 bytes; stage2 and stage3 are identical, on wasmtime 27.0.0 and on Node. Its memory grew from 858 to 923 pages (the name buffer is 4 MiB). Compile time on its own source: 4.55 ms against 5.6 ms for 0.19 (median of 41 interleaved runs, wasmtime, process start included). The one-line program is a tie, 2.56 against 2.59 ms. I did not make a claim from the first number beyond "no slower".

Adversarial pass: `conformance/mutate.py` has 8 new struct mutations and kills 48 of 48. I chose them knowing which cases exist, so this shows the cases cover those mutations, not that they cover all faults. About 24 reject cases were checked by hand against the position and the reason in both compilers. Limits found by stress: 1,024 statics compile and are byte identical; 1,025 arrays are refused by D ("too many arrays for this compiler") while Python accepts them. The limit is shared with `array` declarations. A function with 30,000 or more field accesses hits the 1 MiB function-body buffer. 100,000 accesses over 500 functions are identical and run; 200,000 are refused by the 2 MiB code buffer, and the same happens with plain `a[0]` accesses, so it is an existing limit and not a struct one. My first note in `docs/limits.md` blamed the name buffer. That was a guess and the measurement showed it was wrong, so I corrected it. `verify/structs_stress.py` runs these cases in `make verify`.

How to break it: `python3 verify/structs_stress.py`; declare a struct, use `p.x` before the static, use a struct name as a variable, put a trailing comma in a struct, or use `p.z` for a missing field, and compare the two compilers' message and position. Try `python3 verify/fuzz.py 99 3000`.

## 0.21: constant folding (the first step of the optimizer)

An integer expression made only of literals, unary `-` and `!`, and the binary operators other than `&&` and `||`, is replaced by its value, in both compilers (`cf` in `compiler/src/05_emit.dw`, `fold` in `reference/dwasm/codegen.py`). A division or remainder by zero, or of the minimum value by -1, is not folded, so the trap stays. Past a nesting depth of 40 nothing is folded, in both. This is only constant folding. I do not call it an optimizer yet: there is no dead code removal and no algebraic rewrite, and I did not measure run time.

Measured: over 126 programs (examples, conformance, the compiler itself) the output is 168,474 bytes with 0.20 and 167,660 with 0.21 (0.5 percent smaller); 27 programs changed. The compiler's own output went from 32,149 to 31,778 bytes. `dwc.wasm` itself is 31,778 bytes. It was 31,224 under 0.20, which is the folding code plus a changed output; I did not separate the two. stage2 equals stage3 on wasmtime 27.0.0 and Node, and `make ddc` still gives A == B == C (the Python compiler, the compiler run on wasmtime and Node, and `dist/dwc.wasm` all give sha256 4f4c6b689acd6f08). Conformance is 108 accept (5 new fold cases with outputs I worked out by hand) and 141 reject, 0 failures on both compilers. `verify/chrome.py` on Chrome 157.0.8103.78: 124 programs, 0 differences. `verify/fuzz.py` seeds 71, 72 and 73 at 1,500: byte identical (1,454 to 1,464 per seed, the rest rejected by both).

The semantic gate is `verify/fold.py`. Each random constant expression (edge values, division by zero, minimum by -1, nested, `i32` and `i64`) is compiled with literals inline and again with every literal in a local variable, which cannot be folded. Both forms must print the same text and trap in the same cases, on both compilers, and the D and Python bytes must be identical. Seeds 1, 3, 11, 12, 13 (1,620 programs): 0 failures, 12 to 17 percent trap in both.

Adversarial pass. Three things were found.
1. The 0.5.0 check in `make ddc` (the Python compiler on the 0.5.0 source against the Rust-built seed) failed once folding went in, because the seed predates folding. The check is still valid only without folding, so `tools/ddc.py` now turns it off for that one compile (`codegen.FOLD`). The line it prints is true for that setting, and the README and SPEC say folding is part of the reference behaviour.
2. `web/dwc.wasm` was stale and `verify/chrome.py` reported 26 differences until I refreshed it. The check caught it, as it should.
3. I mutated the fold code to see what kills it: subtraction as addition breaks the compiler's own bootstrap (the compiler contains constant expressions), so that one is killed by `make bootstrap` and never reaches `fold.py`; a wrong minimum-value guard is caught (1 of 120 programs, seed 3); skipping the `i32` wrap is caught (2 of 120); the Python remainder written as `a % b` is caught (8 of 120). The mutants were chosen by me, so this shows `fold.py` catches these faults, not all faults. The generator reaches an `i64` comparison only through operands typed by context, so `i64` comparisons are folded but tested less than the rest.

How to break it: `python3 verify/fold.py 99 1000`; write `print(2147483647 + 1)`, `print(1 / 0)` or `print((-2147483647 - 1) / -1)` and compare with `wasm-tools print`; nest 41 parentheses of constants and see where the fold stops; look for a literal expression whose folded value differs from a run with the literals in variables.

## 0.22: a Lean model of the constant folder

`lean/Fold.lean` (Lean 4.15.0, core only, no Mathlib; `make lean`) models the folder as a function on expression trees over `BitVec w` and proves two things.

1. `fold_sound`: if the model of the folder answers a value for an expression, the WebAssembly semantics of that expression (division and remainder trap on zero, signed division traps on the minimum by -1) answers the same value. So a fold neither removes a trap nor changes a value, for every width and every expression. The folder is also stricter than WebAssembly in one place: it leaves `min % -1` alone, which WebAssembly defines as 0. The proof says that is safe, not that it is needed.
2. `add64`, `sub64`, `mul64`, `neg64`: the D compiler computes an `i32` operation in `i64` and wraps with `i64(i32(v))`. These lemmas show that equals the 32-bit operation for all inputs.

What this does not prove: that the D or Python source implements the model. The model is my hand translation. The link between them is the test `verify/fold.py`, which is a test and not a proof. It also does not cover the parser, the type checker, or the bytes of the emitted constant. The first theorem depends on the axioms `propext` and `Quot.sound` only. The four wrap lemmas use `bv_decide`, which calls the CaDiCaL SAT solver and adds `Lean.ofReduceBool`, so they trust that solver's result and the Lean compiler. `make lean` prints the axiom lists.

Adversarial pass: I broke the model two ways to see if the proof notices (the folder's remainder guard removed; multiplication changed to addition in the WebAssembly side only). Both made `fold_sound` fail to check. A false wrap lemma (`a + b` against `a - b`) gets a counterexample from `bv_decide` (`a = b = 0xffffffff`). That shows the theorems are not vacuous, nothing more. I did not find a way to state a gap in the model itself other than the one above, so the claim stays limited to "the model is sound".

How to break it: `make lean`; edit `foldOp` so it folds something WebAssembly would trap on, and see the proof fail; or find an expression where `fold` in the model and the real compiler disagree (that would be a modelling error, `python3 verify/fold.py` is the place to look).

## After 0.22: identity rewrites, a negative result

I tried rewriting `x + 0`, `x - 0`, `0 + x`, `x * 1`, `1 * x` and `x / 1` to `x`, in both compilers, with a gate in the style of `verify/fold.py`. The gate passed. The gain did not: over 128 programs the output went from 168,650 to 168,623 bytes (27 bytes, 3 programs changed), the compiler grew by 257 bytes, and its own output did not change. I did not keep it. The patch, the gate and the numbers are in `experiments/identity-rewrites/`. Dead branch removal and strength reduction are not done; I have no evidence they would do better on these programs, and I will not add them without a measured gain.

The 0.22 model is also tied to the compilers by a generated test, `verify/leanfold.py` (part of `make lean`): random constant expressions are sent to the Lean `fold` through `lean --run`, and the compiled programs (D and Python, bytes identical) must print the value the model gives; where the model leaves an expression alone, the program must behave like the unfolded form. Seeds 1 and 2 (700 expressions): the model folds 606, leaves 94, 0 failures. Breaking the model on purpose (`<` made `<=` in the WebAssembly semantics, which keeps the proof valid) is caught: the test fails. This is a test, not a proof, and it does not reach depth above 5.

## 0.24: strength reduction of division by a power of two

Signed `x / 2^k` and `x % 2^k`, with `x` a variable and the divisor a literal power of two, are emitted as shifts (add the sign bit shifted down, then an arithmetic shift; the remainder is `x - ((x / 2^k) << k)`), in both compilers. This came from the gap table in `bench/gap/GAP.md`: collatz was the kernel furthest behind clang -O2.

Measured on the seven kernels in `bench/gap/` against the v0.23.0 compiler, 31 interleaved rounds, `wasmtime run` 27.0.0, median: collatz 313.8 ms to 109.4 ms (0.35 times), module 468 to 492 bytes. The other six kernels are within 1 percent (no division by a power of two in them). For reference from the gap table, clang 18.1.2 -O2 takes 73.3 ms on collatz, so dwasm is still 1.5 times slower there; wasm-opt -O3 on the old output gave 204 ms. The compiler grew from 31,778 to 32,323 bytes. Conformance is 109 accept (the new case has outputs I worked out by hand, including the minimum values) and 141 reject, 0 failures.

The gate is `verify/strength.py`: for edge values of `x` (minimum, maximum, -1, powers of two) and divisors (powers of two, one off a power of two, 1, 3, large), the program with the divisor as a literal (reduced) and with it in a local (not reducible) must print the same, and the D and Python bytes must be identical. Seed 1 and seed 3: 180 programs, 5 divisors each, 0 failures.

Adversarial pass: I broke the code three ways. Changing the shift that moves the sign bit down (`bits - k` to `bits - k + 1`) and using a logical shift for the sign were both caught (all 60 programs fail). The third change, letting the loop accept 2^31 for `i32`, was not caught, and it cannot be: a literal 2^31 in an `i32` context is already wrapped to the minimum value before the check, so that guard is redundant. That is an equivalent mutant, not a hole in the test. The reduction needs the dividend to be a variable, so `(a + b) / 2` is not reduced; it would need a temporary local, and I have not added local allocation.

How to break it: `python3 verify/strength.py 99 500`; try `x / 2147483647`, `x % -4`, `x / 1`, and the minimum value divided by 2 and by 1073741824 and compare with `wasm-tools print` and the result of a run.

## 0.25: inline bounds checks for variable indexes

Before, every array access called the `abounds` helper. Now an access whose index is a variable carries the check inline (`local.get i; i32.const size; i32.ge_u; if unreachable end`), in both compilers. The condition and the trap are the same as the helper's. Other index expressions still call the helper, because inlining them needs a temporary local and I have not built local allocation yet. Struct fields still use the helper too (a constant index); that is the sugar design from 0.20, and it is now the reason struct access is slower than array access with a variable index. I have not changed it.

Measured on the gap kernels, v0.24.0 against 0.25.0, 31 interleaved rounds, `wasmtime run` 27.0.0, medians: sieve 69.6 ms to 48.0 ms (0.69 times; clang 18.1.2 -O2 is 41.9 ms in the gap table), module 587 to 607 bytes. matmul 11.2 to 11.0 ms (noise: its inner index is an expression). The five other kernels are unchanged. The compiler grew from 32,323 to 32,384 bytes. Conformance is 111 accept (two new trap cases with hand-worked outputs) and 141 reject, 0 failures on both compilers.

The gate is `verify/bounds.py`: arrays of `i32` and `i64`, sizes 1 to 9, reads and writes at in-range and out-of-range indexes (negative, equal to the size, the minimum, the maximum), written once with a plain variable index and once as `(i + 0)` which uses the helper. Same output and same trap behaviour are required, and the D and Python bytes must be identical. Seeds 1 and 4: 600 programs, 91 of them trap, 0 failures.

Adversarial pass: the first version of the generator trapped in 182 of 200 programs, so most accesses after the first out-of-range one were never run. I changed the generator to make out-of-range indexes rare (0 to 8 percent per access), which gives 38 and 53 trapping programs in 300. I also broke the code two ways (signed instead of unsigned compare, size plus one). Both were caught only because the D compiler's bytes then differ from Python's. I did not check that a behaviour test alone would catch them. That is a weaker result than I wanted: the gate's behaviour comparison is only as strong as that D-versus-Python comparison for these two faults.

How to break it: `python3 verify/bounds.py 99 500`; access an array with a negative variable, with the size, and with 2147483647, as a read, a write, and inside an expression like `a[i] + a[j]`.

## 0.26: a temporary local, and no helper call on array accesses

Redesign of the 0.17 bounds-check helper and of the 0.20 struct sugar's cost. Every function now has one extra `i32` local, the first after its parameters; the emitter uses it as a temporary (2 bytes per function). With it, an array index that is any expression is checked inline: `local.tee t; i32.const size; i32.ge_u; if unreachable end; local.get t`. A literal index inside the array needs no check at all, which includes every struct field (index 0). A literal index outside the array still calls the helper, and always traps. Both compilers make the same choices.

Measured, v0.25.0 against 0.26.0, interleaved, `wasmtime run` 27.0.0, medians: matmul 11.6 ms to 8.3 ms (0.72 times; clang -O2 is 5.8 ms in the gap table); a new struct kernel, `bench/gap/structs.dw` (20 million iterations of two field updates), 88.6 ms to 43.3 ms (0.49 times), module 488 to 462 bytes; fib, collatz, sieve and gcd within 1 percent and 2 to 4 bytes larger each, the cost of the reserved local. The compiler is 32,834 bytes (32,384 before). Conformance is 113 accept (two new cases with hand-worked outputs; my first expected output for one was wrong and I corrected it after both compilers agreed with each other and not with me, checked by hand) and 141 reject, 0 failures.

Gate: `verify/bounds.py`, changed. Before, the second form was the same compiler with `(i + 0)`. Now the comparison is against the v0.24.0 release, where every access calls the helper, with each access written through a variable, an expression (`(i + 0)`, `(i * 1)`) or an in-range literal. Seeds 5 and 6 (300 programs, 34 trap): 0 failures. This also answers the weak spot I reported for 0.25: I applied a fault (signed compare in the temporary path) to both compilers identically, so the D-versus-Python comparison cannot see it, and the gate caught it by behaviour (6 of 150 programs failed, with different output from v0.24.0). Not yet done: a mutant for every new branch (the literal-in-range case has no mutant, because breaking it means a wrong number of checks, which only shows as a missing trap, and the generator makes that rare).

How to break it: `python3 verify/bounds.py 99 500`; a function with many array accesses and lets (the temporary is the local after the parameters, so a wrong index would corrupt a let); an index expression with a call inside it, which uses the temporary while the call may use it too (it cannot: the temporary is per function).

## 0.27: the bounds helper only when a literal index is out of range

After 0.26 the `abounds` helper was still emitted in every module that had an array, even though the only access that still called it was a literal index at or past the size. Now the module carries it only when the program contains such an access. A module with arrays but only variable, expression or in-range literal indexes has no helper: 21 bytes smaller (the type entry, the function entry and the code entry). The checker records the condition (`S_NEEDB` in the D compiler, a walk of the parsed tree in the Python one) and both compilers make the same decision.

Measured, v0.26.0 against 0.27.0, 15 interleaved rounds, `wasmtime run` 27.0.0: no runtime change, as expected for a change that only removes unreached code. structs 88.7 ms to 88.4 ms, module 462 to 441 bytes; sieve 97.3 to 96.8 ms, 609 to 588 bytes; matmul 15.8 to 16.4 ms (noise), 722 to 701 bytes; collatz and fib, which have no arrays, unchanged at 496 and 422 bytes. The compiler is 32,981 bytes (32,834 before): the checker grew more than the helper it saves, which is the trade this project keeps making for smaller output. Conformance is 113 accept and 141 reject, 0 failures on both compilers. Diverse double compiling is green: the Python compiler, the D compiler under wasmtime and under Node and `dist/dwc.wasm` all give 32,981 bytes with the same sha256, and the Python compiler still reproduces the Rust-built 0.5.0 seed.

Gate: `verify/helper.py`, new. Programs read and write arrays of `i32` and `i64` at literal in-range indexes, at a variable, at an expression, and in some programs at an index outside the array; some also touch struct fields. The gate compiles each program with the current compiler and with the v0.26.0 release, which always carries the helper, and requires the same output and the same trap from both; identical bytes from D and Python; a module that `wasm-tools` 1.219.1 validates; and, from the function list that `wasm-tools print` shows, the helper present exactly when the generator put a non-negative literal index at or past the size. Seeds 1 and 2 (123 programs each, 6 and 3 trap): 0 failures. The helper is present in 5 and 3 of them and absent in the rest.

Adversarial pass: the first version of the change decided the condition only where the checker sees a read (`a[i]`), not where it sees a store (`a[i] = v`), so `a[5] = 3` on a five element array would have called a helper that was not emitted. The emitter's new internal check turned that into a compile error on the first conformance run (`array_oob_trap`), so the mistake was loud, not a broken module; the fix was to move the decision into one function that both paths call. The gate also caught my own wrong expectation: I counted a negative literal index as needing the helper, but `-1` parses as unary minus, so it takes the inline check through the temporary and needs none; I corrected the expectation, not the compiler. A third fault was mine and the depth check found it: the Python compiler's scan for the condition walked the parsed tree with recursive generators, which is quadratic in the depth of an expression (each `yield from` re-walks the whole chain), so a 100,000 deep expression went from seconds to minutes. `verify/depth.py` stopped finishing, I timed the scan alone (over 100 s where the compile itself is 3 s), replaced it with an explicit stack, and it is 0.44 s on the same input; depth is 7 shapes x 3 sizes, 0 failed, 21 compared with the Python reference, 36 s. That is the depth gate doing its job on a change that had nothing to do with nesting.
Weak spot: the gate reads the function list from `wasm-tools`, so a compiler that emitted the helper in a different shape would read as absent, and the check on the helper's presence is a structural one, not a proof.

How to break it: `python3 verify/helper.py 99 500`; an array access whose index is a `const` that resolves to a literal at the size (it is a literal node, so it must call the helper); a store rather than a read; a program that reads out of range only on a path that never runs, where the module must still carry the helper.

## 0.28: strength reduction when the dividend is an expression

Until now `x / 2^k` was reduced only when `x` was a variable, because the sequence reads the dividend two or three times. The temporary local from 0.26 changes that: the dividend is evaluated once, kept with `local.tee`, and read back with `local.get`, so `(lo + hi) / 2` is reduced as well. The rule applies to a literal power of two divisor, a dividend that is not a literal, and a dividend that is a variable or an `i32` expression. An `i64` expression as the dividend is not reduced yet: the temporary is `i32`, and an `i64` temporary would cost a second reserved local per function. That is the next item, not a claim.

Measured on a new kernel, `bench/gap/midpoint.dw` (20 million iterations of a binary search midpoint, `(lo + hi) / 2`), v0.27.0 against 0.28.0, 15 interleaved rounds, `wasmtime run` 27.0.0: 172.3 ms to 88.6 ms (0.51 times), module 457 to 468 bytes. The compiler is 33,152 bytes (32,981 before). Conformance is 113 accept and 141 reject, 0 failures on both compilers, and diverse double compiling is green: Python, the D compiler under wasmtime and under Node and `dist/dwc.wasm` all give 33,152 bytes with the same sha256, and the 0.5.0 seed is still reproduced.

Gate: `verify/strength.py`, rewritten, because the old one could not see this. It wrote every dividend as a variable, so a reduction that only handled variables passed whatever the compiler did with an expression. The new gate writes the dividend five ways (a variable, a sum, a product, a call, an array element) and adds the assertion the old gate was missing: with `wasm-tools print`, a literal power of two must leave no signed division or remainder in the module, while the same program with the divisor in a local must have exactly one. That is a structural oracle that does not depend on either compiler agreeing with itself. Seeds 1, 2 and 5 (240 programs, 98 reduced): 0 failures.

Adversarial pass: three faults. The first version pushed one value too many in the D emitter (the `local.tee` leaves one, so a division needs one `local.get`, not two) and produced an invalid module; the second pushed one too few. Both compilers agreed byte for byte on the broken module, so diverse double compiling would not have caught either, and the module validator did. The third was found by the new gate's own assertion: an `i64` dividend with the `i32` temporary is a type error, which is why the rule stops at `i32` expressions for now. The gate also taught me something about itself: my first version counted `2^(bits-1)` as a divisor that cannot be reduced, while `log2_exact` accepts it, so I fixed the expectation, not the compiler.

How to break it: `python3 verify/strength.py 99 500`; a dividend that is a call with side effects (it must be evaluated once, not twice); a dividend that is itself a division; a remainder with a negative expression dividend.

## 0.29: a 64 bit temporary, so an i64 expression dividend is reduced too

0.28 could only reduce an expression dividend of type `i32`, because the temporary local was `i32`. Every function now reserves two temporaries after its parameters, `i32` then `i64`, and the reduction picks the one that matches the dividend. User locals start two slots after the parameters instead of one, and the locals declaration is 2 bytes larger per function. A new kernel, `bench/gap/midpoint64.dw` (20 million iterations of a 64 bit binary search midpoint), measures the win: v0.28.0 against 0.29.0, 21 interleaved rounds, `wasmtime run` 27.0.0, 93.0 ms to 37.6 ms (0.40 times), module 457 to 470 bytes. The other gap kernels are 2 bytes larger and unchanged in time (matmul 0.99, sieve 1.00 over 21 rounds). The compiler is 33,429 bytes (33,152 before).

Gates: `verify/strength.py` now expects the reduction for every dividend form and both types, and it is green with 43 of 60 programs reduced in seed 1, 0 failures. `verify/bounds.py` (100 programs), `verify/helper.py` (80), `verify/fold.py` (150), `verify/fuzz.py` (300 programs) and conformance (113 accept, 141 reject) are green on both compilers, and diverse double compiling is green at 33,429 bytes with the 0.5.0 seed still reproduced.

Adversarial pass: the shift of every user local index by one is the risk in this change, and the gate that would see it is any program with `let` and an array access in the same function, which `verify/bounds.py` and the fuzz generator both produce; nothing failed, and the D and Python bytes stayed identical. A weaker point: the two temporaries are always reserved, even in a function that needs neither, which is the 2 bytes per function this costs; the alternative is per function allocation, which is not built.

How to break it: `python3 verify/strength.py 99 500`; a function with an `i64` dividend and more than 128 locals (the index stops being one byte); an `i64` remainder with a negative expression dividend.

## 0.30: `&&` and `||` are booleans

The last of the value warts. `a && b` used to evaluate to the right operand when the left was not 0, so `7 && 9` was 9, while `a || b` was 1 or the right operand; the two operators disagreed about what they return, and the spec called it a wart that was kept because both compilers did it. Now both are 0 or 1 and both still short circuit. The cost is a compare against 0 in each operator, 3 bytes per occurrence, and the compiler grew from 33,429 to 33,975 bytes. Two conformance expectations changed, `or_value` and `short_or`, because they asserted the old values; that is a language change, written into SPEC section 4.

Gate: `verify/boolean.py`, new. It works the answer out itself from the numbers it put in the program (not from another compiler), covers `&&`, `||`, nesting and both conditions and values, and checks that the right operand is not evaluated when the left decides (a call that prints its argument). Seeds 1 and 4 (63 programs each): 0 failures. The reference interpreter changed with the compilers, so `verify/fuzz.py` still compares against it.

Adversarial pass: the first version of the gate generated `i64` operands, which the language rejects ("logical operators take i32 operands"), so the gate was wrong and the compiler right; I fixed the gate. The seed mode of the Python compiler keeps the old code behind `FOLD`, so the Rust-built 0.5.0 seed is still reproduced byte for byte, and diverse double compiling is green at 33,975 bytes.

How to break it: `python3 verify/boolean.py 99 500`; `a && b` where `b` is a call that traps (it must not be evaluated when `a` is 0); `a || b` inside a `while` condition; `!` applied to the result.

## 0.31: the limits are counts, and both compilers agree on them

Every hard limit of the compiler is now a measured pair, the largest program it accepts and the smallest it refuses, and both compilers check the same numbers with the same message at the same position. The Python reference used to accept every one of these overflows and produce a module where the compiler in D refused, so "both compilers accept the same programs" stopped at the first limit and nothing tested it. `verify/limits.py` now builds both sides of thirteen limits and requires wasmtime, Node and the reference to agree, byte for byte when the program is accepted and text for text when it is refused.

The table: source 4,194,303 bytes; 16,384 constants; 1,024 globals; 1,024 arrays (one per static field, so a static struct is capped by this too); 256 structs; 2,048 fields in all structs; 30,000 functions; 4,096 exports; a 16,127 byte string literal; 65,534 locals in one function (65,531 since 0.40 reserved five temporary locals); 65,517 parameters (1,000 since 0.37, the validator's ceiling); 262,143 nested brackets. Two messages changed, both only at a limit: the 4,097th export now says `too many exports for this compiler` instead of `the program is too large for this compiler`, and the local limit is one check in the checker that names the `let` which does not fit, where it used to be two buffer overflows (the 65,537th `let` at the statement, the 65,535th at position 1:1 with the generic message). The compiler grew from 33,975 to 34,106 bytes.

The reference now prints the same diagnostic as the D compiler, the message, the source line and the caret, so a refusal is identical across all three. The gate took 56 seconds for thirteen limits on this machine.

Adversarial pass: the first thing it found was a bug in the reference that had nothing to do with limits. At 262,143 nested brackets the reference raised `RecursionError`, printed a traceback on standard error, wrote nothing to standard output and exited 0, which a gate reads as "accepted, empty module". It now exits 2 with an internal error. Its own ceiling is 111,108 brackets (four Python frames a bracket against a 1,000,000 recursion limit), measured and written down in `docs/limits.md` rather than hidden. The second find: the source-size refusal prints an empty excerpt line in D, because the check runs before the source is loaded, so the reference has to print an empty line and a caret too. The third: the parameter ceiling is not a count at all but the 65,536 byte type section, 65,517 accepted and 65,518 refused, so the reference compiles a function with 65,518 parameters while D refuses it. That divergence is the one this release leaves open, with its number in `docs/limits.md` and a note in the gate, because modelling it means copying the D compiler's buffer layout into the reference and losing the independence that makes it worth having.

Documentation this pass corrected, all of it measured now: `docs/limits.md` said the language has no arrays, structs or globals (arrays arrived in 0.17, structs in 0.20, globals in 0.16), gave the source limit as 512 KB and the tree as about 190,000 nodes, and this README's opening line still called the compiler 25,540 bytes, which was 0.8. The measured numbers are in the table above.

How to break it: `python3 verify/limits.py` after changing a limit in one compiler only; a function with 65,517 parameters and 17 `let`s (accepted) against 18 (refused at 19:9); a source of exactly 4,194,303 bytes that ends inside a token; nesting between 111,108 and 262,143, where D compiles and the reference reports an internal error.

## 0.32: the seed mode is an argument, not a flag

The Python compiler has one compile mode besides the normal one: without the optimisations, because the 0.5.0 seed predates all of them and `make ddc` reproduces that seed from the 0.5.0 source. That mode used to be a module-level flag in `reference/dwasm/codegen.py`, which made it process state: every compile in the process depended on what had run before it, and the line `ddc.py` printed, saying the Python compiler reproduces the Rust-built seed, was true only for a setting the line did not name. It is now an argument to `compile_program`, per compile, and the printed line says "folding off". `ddc.py` compiles the current source again after the seed compile and checks it still matches `dist/dwc.wasm`, so a leak would show. Nothing in the emitted bytes changed: `A == B == C` at 34,106 bytes, the seed reproduced byte for byte, conformance 113 accept and 141 reject on the reference, and a 200 program fuzz seed byte identical.

## 0.33: dead code is not emitted

Statements after a `return` or a `trap()`, the body of a `while 0`, and the branch an `if` on a literal does not take were all emitted, and none of them can run. They are dropped now. Measured on the gate's programs: `while 0 { print(12345); }` 346 to 327 bytes, `if 0 { print(12345); }` 332 to 321, code after `return` 328 to 322, code after `trap()` 322 to 319, a dead `if` holding a dead `while` 342 to 318. The compiler is 34,925 bytes (34,106 before), because the walk that decides whether a dropped region declares a local costs more than the bytes it saves on programs this small.

The rule is conservative on purpose: a region that declares a local anywhere inside it is left in place. Locals are positional in the locals declaration, so a local that is not declared would move the index of every local after it, and the module would validate and compute the wrong value. That is one documented limitation rather than a quiet wrong answer. The Python reference applies the same rules, and they are off in the seed mode, so the Rust-built 0.5.0 seed is still reproduced byte for byte.

Gate: `verify/dead.py`, new. Six shapes that must lose their marker constant (counted in `wasm-tools print`), three that must keep it (`if 1`, a `while` whose condition is not a literal, a dead region that declares a local), and for every one of them the module must validate, the program must print the same output, and both compilers must produce the same bytes. 9 cases, 0 failures.

Adversarial pass: the first version of the gate counted the marker with `wasm-tools print /dev/stdin`, which read nothing, so every case looked green while the compiler had changed nothing. The gate was wrong and the compiler untouched, which is the order to find it in. The second: `trap;` without parentheses is a parse error ("unknown variable"), so the dead shape is `trap();`. The third: a function whose last statement is dropped still gets the trailing `unreachable` the compiler adds when a body does not end in a return, so such a program is 1 byte above the minimum, which is harmless and noted rather than special cased.

How to break it: `python3 verify/dead.py` after removing a rule from one compiler; `if 0 { let x: i32 = 1; } print(x);` must stay a rejection ("unknown variable"); a dead region with a local followed by a live local, which must keep both slots and print the right value; `while 0 { }` inside a function whose last statement is that loop.

## 0.34: loop-invariant code motion

An expression inside a `while` body whose leaves are literals and locals the body never assigns, built only from operators that cannot trap, is computed once before the loop into a third temporary local. A call, an array read, a global, and a division or a remainder never move, because each can trap or change between iterations; nor does anything that reads a local the body declares or assigns. Names are compared by their source text, so a shadowing declaration in a nested block makes the expression look assigned and costs the optimisation. The meaning of the program is the same either way.

The third temporary shifts every user local by one slot, so the checker, both compilers and the locals limit moved together: 65,534 `let`s in one function before, 65,533 now, and `verify/limits.py` measures the new pair.

Measured, `s = s + (a*b+7)` over 20,000,000 iterations, five interleaved rounds, `wasmtime run` 27.0.0: v0.33.0 11.8 ms median (11.5 best), 0.34.0 10.3 ms (10.2 best), 1.13 times faster; the module is 393 bytes against 387. The compiler is 36,852 bytes against 34,925, about 1,750 of that being the new pass in its own source.

Gate: `verify/hoist.py`, new. Three programs that must move an operation out of the loop and three that must not (the loop variable, a division by a local, an array read that both compilers reject), each checked in `wasm-tools print` for where the operation ended up, for validation, for the program's output and for identical bytes from both compilers. 6 cases, 0 failures.

Adversarial pass: the first attempt wrote the block and loop opcodes directly instead of pushing them as tasks, so the hoisted value was emitted inside the block and recomputed every iteration. The gate caught it before it was committed. The Python reference needed one rule the D compiler gets for free: a local declared in a block inside the loop is out of scope when the loop is emitted, and it answers "not invariant" there, which is the same answer D reaches through its assignment walk.

How to break it: a loop body that assigns the local the invariant reads must keep the expression in the loop; a nested loop, where one hoist per loop replaces the remembered node; `while 0` with an invariant in it, where the hoist runs zero times; an invariant whose left side is a division, which must not move.

## 0.35: inlining of one-expression functions

A call to a function whose body is exactly `return <expr>;`, where the expression holds no call and at most 24 nodes and reads every parameter at most once, is replaced by a copy of that expression with the arguments substituted, when every argument is an integer, float, boolean or name literal. A parameter read at most once means the argument is evaluated once either way, but not necessarily in the same order relative to the other arguments, so an argument holding a call or a side effect could move; that is why arguments must be literals or names. The callee keeps its own function: dropping it would renumber every function after it in the code section, which is dead function elimination and a separate change with its own gate. So a helper called once does not make the module smaller, it makes it faster.

Measured, `s = s + add7(i)` over 20,000,000 iterations, five interleaved rounds, `wasmtime run` 27.0.0: v0.34.0 21.0 ms median (20.4 best), 0.35.0 12.2 ms (10.8 best), 1.72 times faster; the module is 392 bytes against 391, one byte more, because the inlined body costs a byte more than the call it replaces. The compiler is 38,823 bytes against 36,852.

Gate: `verify/inline.py`, new. Four programs that must lose their call instruction (one parameter, two parameters, a local argument, a function called twice) and three that must keep it (a parameter read twice, a body with a local, an argument that is itself a call to a function that is never inlined), each checked by counting the calls in the caller in `wasm-tools print`, for validation, for the program's output and for identical bytes from both compilers. 7 cases, 0 failures.

Adversarial pass: the first version stopped at a built-in call without walking its arguments, which left `memcopy(CLS, class_table(), 256)` uninlined in the compiler's own source. The two compilers then differed by 2 bytes and `make ddc` caught it, which is the reason the byte-identity check runs on the compiler itself and not only on small programs. A built-in is never inlined; the calls among its arguments now are.

How to break it: a function whose body is `return x + x;` must keep its call, because the parameter is read twice; an argument that is a call must not be inlined at that site; a function called from itself, which must not inline forever; an inlined body inside a loop, where the substituted expression then becomes a candidate for hoisting and must still be computed the same way.

## 0.36: common subexpressions inside one statement

When both sides of an `i32` binary node are the same expression, built only from names and literals and operators other than `/` and `%`, the compiler evaluates it once into the first temporary local and reads it back for the second side. A call is never commoned (it can have an effect), nor an array read (it can trap and its address can change), nor a division or remainder (it can trap). The same expression in two different statements is not covered, because that needs liveness across statements, and neither is an `i64` subexpression, which would need the `i64` temporary to be free at that point.

Measured two ways, and the second is the honest headline. `s = s + (i*a) * (i*a)` over 20,000,000 iterations: 17.8 ms median before (16.6 best), 17.0 ms after (16.4), 1.05 times faster, module 383 to 382 bytes. `s = s + (i*a+b) * (i*a+b)`: 14.9 ms median before (14.7 best), 14.7 ms after (14.4), 1.01 times faster, module 395 to 391 bytes. wasmtime's own optimiser already removes a duplicate multiply inside one basic block, so on that runtime the win is almost entirely in bytes, not clock. The pass stays because the compiler's output should not depend on the engine being clever, and because an interpreter or a minimal engine does not do this. The compiler is 39,583 bytes against 38,823.

Gate: `verify/cse.py`, new. Three programs that must common (a product, a sum, a product inside a loop body) and four that must not (a leaf twice, different operands, a division, an array read), each checked by counting the operation inside the function that holds a marker constant, for validation, for the program's output and for identical bytes from both compilers. 7 cases, 0 failures.

Adversarial pass: the mutation run found two of the first mutants unkillable by any single edit (the array-read case and the static-struct case), so those became comments saying why, and the other two were made killable through new conformance cases instead of being counted as coverage they did not provide. The fuzz generator now emits one-expression helpers called once with a name argument, a repeated product and sum, and an invariant product in a loop body, so all three passes are walked by the differential fuzzer: 386 and 389 byte-identical programs on seeds 1 and 2.

How to break it: `s = s + (a / b) * (a / b);` must keep both divisions; `s = s + arr[i] * arr[i];` must keep both loads; `s = s + (a*b) * (a*b) + (a*b) * (a*b);` where the temporary is reused across two nodes in the same statement; a commoned product inside a loop that also gets hoisted.

## 0.37: dead functions are not emitted

A defined function that no call, export or `main` reaches is left out of the module, and every function index after it moves down in the function section, the code section, the export section and every `call` immediate. The roots are `main` and every exported function; imports are not defined functions and are untouched. This is the size win that 0.35 could not deliver alone: the inliner keeps the callee's own function because dropping it needs renumbering, so a helper inlined at its only call site still cost a function entry and a body. It runs after inlining, in both compilers, in that order, so both drop the same set.

The renumbering needed no remap table. A call site, the export section and `_start` all read the function's own definition index out of the function record, so one pass that writes the new index into that field fixes every reference at once, and a dropped function is marked with -1 so the emit loops skip it.

Measured: the compiler's own module goes from 41,189 to 40,829 bytes, 360 bytes smaller. The seven gap kernels and `examples/primes.dw` are unchanged at 426, 504, 443, 437, 592, 705, 445 and 445 bytes, because every function in them is called. That is the honest shape of this change: it pays only where a program has functions nothing reaches, which the compiler does and the kernels do not. The compiler binary grew from 39,583 to 40,829 bytes, so the compiler is a net 1,246 bytes bigger to make other programs 360 bytes smaller.

Two bugs turned up while making this change, and both are fixed here. The first: a type record wrote its parameter count and result count as single bytes instead of LEB128, so a function with 128 or more parameters produced a module no validator accepts, with `function params size is out of bounds`. Nothing in the corpus has 128 parameters, and the limits gate had only required the compiler to exit 0 on its largest accepted program, not that the module it wrote was valid. Both compilers now write the counts as LEB128; the Python reference already did, so only a function with 128 or more parameters changes bytes, and every existing program is byte-identical.

The second: the parameter limit said 65,517, the type section's byte budget. That figure came from a program whose function was never emitted, and the module was invalid anyway. The real ceiling is the validator's: 1,000 parameters in one function validates, 1,001 does not (measured with `wasm-tools validate` 1.219.1 and wasmtime 27.0.0). Both compilers now refuse above 1,000 with `too many parameters in this function for this compiler`, which removes the last documented divergence between them: `verify/limits.py` now requires the reference to refuse with the same text instead of noting a difference.

Gate: `verify/deadfn.py`, new. Six cases, written and committed red before the pass existed: an uncalled function, a helper inlined at its only call site, two uncalled functions where one calls the other, and a function reached only through a third must lose their function (counted in `wasm-tools print`, and a constant only the dropped function held must be gone from the printed module); an exported function nothing calls and a mutually recursive pair that is called must stay whole. Every case also requires the same output, a valid module and identical bytes from both compilers. 6 cases, 0 failures.

Adversarial pass: two of the gate's first expectations were wrong, and both were wrong in the same direction, which is why the gate counts functions instead of comparing sizes. A function reached only through a third ends at 6 functions, not 7, because the intermediate function is itself a one-expression function called once and inlining removes it before this pass sees it. The keep cases are there for the two ways this change could produce a module that validates and then fails at run time: dropping an exported function would leave an export pointing at nothing, and dropping half a recursive pair would leave a call to a function that is not there.

How to break it: an exported function nothing calls, which must stay; a function called only from a function that is itself dead, which must go with it; a recursive function that is called, which must stay whole; `python3 verify/deadfn.py` after removing the reachability walk from one compiler, where the two compilers then disagree and the byte check fails.

## 0.38: a bounds check the loop has already proved is not emitted

When a `while` condition is `i < N` with `N` a literal, the body contains no `let`, no statement before the access assigns `i`, and the array's size is at most `N`, then `a[i]` in that body needs no bounds check. The condition already says the index is in range, so the check is dead weight on every iteration.

The proof is a walk of the loop body in source order, which records the bound on the index node itself; the address emitter reads that flag, so a marked index is pushed once, for the address, and neither the duplicate push nor the `if ... unreachable` block is emitted. A `let` anywhere in the body stops the walk, because a shadowing name would make the index a different variable. An assignment to the index does not stop the walk, it ends it: every access before that statement is still covered by the condition, and every access after it is not.

Measured: `bench/gap/sieve.dw` goes from 592 to 559 bytes with its four bounds checks down to one, and `bench/gap/matmul.dw` from 705 to 672 with six down to three. Execution time, on precompiled modules with `wasmtime run --allow-precompiled`, 41 interleaved rounds: sieve 59.7 to 51.0 ms median, 1.17x, best 56.7 to 48.1; matmul 8.37 to 8.34 ms, 1.00x, unchanged. The other five kernels are unchanged, because their loops index with an expression or bound a larger array than they index. The compiler grew from 40,829 to 41,900 bytes.

A note on the method, because the first numbers were wrong. `wasmtime run x.wasm` compiles the module first, and that compile varies by more than the effect being measured: the same two modules read 1.15x on sieve and 0.74x on matmul while the compile was inside the measurement. Compiling once with `wasmtime compile` and timing `--allow-precompiled` removed the noise, and the matmul regression disappeared.

Gate: `verify/checkfree.py`, new, committed red before the pass existed. Three proved cases (a read loop, a write loop, a write followed by a stride change) must have zero `i32.ge_u` in the printed module; three keep cases (an index the condition does not bound, a bound larger than the array, an access after the index is reassigned) must keep exactly one. Every case also requires the same output, a valid module and identical bytes from both compilers. 6 cases, 0 failures.

Two bugs, both found by the gate, both fixed here. The first was stack discipline: the index is already on the stack when the address is computed, and the check pushed a second copy for the comparison. Skipping the check without skipping that push left an extra value on the stack, so a proved program printed 27 where it should print 90, and the Python compiler emitted one check too many. The push now sits inside the guard. The second: stores were never proved, and the reason was invisible from the emitter. A store keeps its index bare in the statement node instead of inside an index node, and the marking walk only marked from an index node outward, so a store's index was never marked. One probe separated the two: a read-only loop emitted zero checks, a write-only loop emitted one.

Adversarial pass: one keep case was wrong, in the direction that matters. `a[i] = 7; i = i + 2;` inside `while i < 10` is safe, since the access comes before the increment, so it moved to the proved set. The replacement, `i = i + 1; a[i] = 7;`, traps on the last iteration, which is correct and useless as a gate, so the keep case is now an access after the reassignment, under an `if` guard that keeps it in range.

How to break it: shadow the index with a `let i` in the body, which must keep the check; index an array larger than the bound; use `a[i + 1]`; access the array after the index is reassigned; `python3 verify/checkfree.py` after removing the mark from one compiler, where the two compilers then disagree and the byte check fails.

## 0.39: a value a local already holds is read back, not computed again

When a statement puts a pure expression in a local, and a later statement in the same block holds the same expression, and no statement in between assigns a local that expression reads, the later occurrence reads the local instead of computing the expression a second time. Pure means names and literals with operators that cannot trap: a call, an array read and a division or remainder never qualify. The value table holds four entries, a nested block, `if` or `while` clears it, and so does a statement that contains a call, since a call can change a global.

Measured, and the honest part is the reach: this saves nothing on the programs in this repository. All 133 accept cases and examples and all ten gap kernels compile to the same bytes as 0.38.0, because none of them repeats a pure expression across two statements in one block. The shapes it does catch are in the gate: a repeated expression in the next statement goes from 365 to 359 bytes, and a value reused after its own local is reassigned from 364 to 358. The compiler grew from 41,900 to 43,130 bytes, so this is a net loss today and it stays because it is correct, gated, and the base for the wider form below.

The wider form is not implemented and the reason is in the emitter: reusing an expression that no local already holds means keeping it in the i32 temporary across statements, which needs a mark the task stack can read at the producer and a second at the consumer. The local-reuse form needs neither, so it went first.

Gate: `verify/cse2.py`, new, committed red before the pass existed. Two proved cases must lose one multiplication; three keep cases (an assignment to a local the expression reads, a division, and an expression that differs by one operand) must keep both. Every case also requires the same output, a valid module and identical bytes from both compilers. 5 cases, 0 failures.

Two bugs, both found by gates, both fixed here. The first was unsoundness the gate caught on its first honest run: an entry was dropped only when a statement assigned the local the value was stored in, not when it assigned a local the expression reads, so `let x = a*b+7; a = 9; let y = (a*b+7)*2;` reused the stale value and printed 66 instead of 126. An entry now dies on either. The second was a divergence: the D compiler's table holds four entries and the Python reference's was unbounded, so a program with more than four candidate values was optimized differently by the two compilers. `verify/fold.py` found it at program 86 of seed 1, and the reference now caps at four.

Adversarial pass: the table is cleared by a nested block, an `if`, a `while`, an array store and any statement holding a call, because each can assign a local or change a global the entry depends on. A store to an array cannot change a local, but clearing there costs nothing and removes a class of reasoning.

How to break it: assign a local the expression reads between the two uses, which must keep both; put a division in the expression; call a function between the two uses; nest the second use in an `if` or a loop; `python3 verify/cse2.py` after removing the read-set check from one compiler, where the keep case prints the stale value.

## 0.40: three invariants per loop, not one

0.34 hoisted one expression per loop: the largest invariant in the body, into a single temporary. A body with two invariants hoisted one and recomputed the other on every iteration. This version collects up to three, each into its own temporary, and the body reads each one back.

Three hoist temporaries mean five temporaries per function instead of three, so every user local moves two slots and the locals limit goes from 65,533 to 65,531 in the checker, both compilers, the limits gate, the specification and the limit table. The collected list is in `S_HLIST` with its count in `S_HN`, and `S_HCUR` names the entry being written so the emitter writes that expression instead of reading it back from the temporary it is about to store.

Measured, and the result is a mixed one worth stating plainly. Size: every gap kernel grows, by 4 to 8 bytes, because each function now declares two more locals (collatz 504 to 512, matmul 672 to 676, sieve 559 to 563, structs 445 to 449). Execution: a two-invariant loop of 20,000,000 iterations, compiled once and timed with `--allow-precompiled` over 25 interleaved rounds, is 12.05 ms before and 12.10 ms after, 1.00x. The invariant the compiler no longer recomputes costs nothing measurable at run time, because the JIT in wasmtime already removes it. So this change buys the module what the gate proves (the second and third invariants leave the loop body) and buys the program no measurable time, and it costs four bytes a function. It stays because the gate is the honest measure of what it does, not because it made anything faster.

Gate: `verify/hoist.py` extended from 6 cases to 11, three of them red before the pass could collect more than one node: the second invariant of a two-invariant body, and both extra invariants of a three-invariant body, must leave the loop body. One new keep case: an expression whose operand the body assigns must stay. 11 cases, 0 failures.

One bug, found by the gate: the first version of the collector dropped the "at least three nodes" rule that stops a bare name getting a temporary of its own, so `d` in `s = s + 100 / d` was hoisted into a temporary. The two compilers then disagreed about the bytes (the D compiler's leaf emitter does not consult the hoist list, the Python one does), which is exactly the divergence the byte check exists to catch. The rule is back and both collect in the same order.

How to break it: a loop body with four invariants, where the fourth must stay; a nested loop whose body hoists, which replaces the enclosing loop's list and costs speed but not correctness; an invariant that reads a local the body assigns after it, which must stay; `python3 verify/hoist.py` after changing the collection order in one compiler, where the two then pick different nodes and the byte check fails.

## 0.41: the same i64 expression twice

The common subexpression rule from 0.36 was limited to `i32`, and the reason was the temporary, not the rule: the only temporary the emitter knew when it was written was the i32 one. The i64 temporary has existed since 0.29 for a strength-reduced 64 bit dividend, so an `i64` node now commons into it, under the same argument: the node is pure, so it holds no division or remainder, and its tee and read back both finish before any sibling of the node is evaluated.

Measured: `print((a * b) + (a * b))` on two `i64` locals goes from 350 to 349 bytes, and one `i64.mul` per evaluation is gone. One byte is the whole size win, because the tee and the read back cost four bytes and the second product cost five. The gap kernels are unchanged, since none of them repeats an `i64` expression inside one statement. The compiler grew from 43,966 to 43,996 bytes.

Gate: `verify/cse.py` from 7 cases to 10. Two proved: an `i64` product twice, and an `i64` sum twice, each must keep one operation. One keep case: an `i64` division twice, which must keep two, because a division can trap. 10 cases, 0 failures.

How to break it: an `i64` division on both sides, which must stay; an `i64` expression whose sides differ by one operand; a strength-reduced `i64` division next to a commoned `i64` expression in the same statement, where both want the i64 temporary and the commoned pair has to finish first; `python3 verify/cse.py` after removing the i64 branch from one compiler.

## 0.42: a remainder tested against zero is an and

`(x % 2^k) == 0` is now `(x & (2^k - 1)) == 0`, and the same for `!= 0`, in both compilers. It is sound for a negative `x`, because `x % 2^k` is zero exactly when the low k bits are zero, so the sign of the remainder never reaches the comparison. The mask has to fit a task argument, so k stops at 30.

Measured on `collatz`: 119.2 ms to 110.8 ms, 512 to 495 bytes. Gate: `verify/remtest.py`, 7 cases (4 fire, 3 keep: not a power of two, compared against 1, compared with `!= 2`), each requiring the output unchanged, the module valid, and both compilers byte for byte equal. The gate was written after the implementation for this change, because I had already isolated the cause by hand-editing dwasm's own `.wat`; the next one was written before.

## 0.43: an if with two assignments of one value is a select

`if c { x = a } else { x = b }` with one assignment in each arm becomes `x = select(a, b, c)`. `select` evaluates both values, so the rule is strict: a division or remainder is allowed only with a constant divisor other than 0 and -1, and a call, an array read or a cast that could trap keeps the branch.

Measured on `collatz`: 110.8 ms to 96.1 ms (118.2 to 96.1 over 0.41.0), 495 to 490 bytes. Gate: `verify/select_gate.py`, 9 cases (3 fire, 6 keep), the same four requirements. After 0.42 and 0.43 the remaining difference to clang on this kernel was a sign fixup on a signed halving, which needs to know the value is not negative.

## 0.44 and 0.45: a pointer for an array walked by the loop counter

A loop whose body ends with `x = x + k` (k a positive literal) and never assigns `x` anywhere else walks each access `a[x*c + t]` with a pointer local: it starts at `base + (c*x + t) * esize` before the loop and adds `c*k*esize` at the end of each iteration, instead of a multiply, an add and a shift every time. The terms `t` can be variables the body never assigns (`i * 100` in `a[i * 100 + j]`), and a term that reads the counter, an array, or a call is rejected. The pointer locals are numbered after the function's own, so no user local moves. 0.44 was the analysis committed alone, with the compiler's output byte for byte identical to 0.43; 0.45 wired it into both compilers.

The first measurement was a small result and I wrote it down as one: `matmul` 10.1 ms to 9.4 ms, 676 to 778 bytes, `sieve` unchanged. A hand-built module with the checks deleted had run in 6.3 ms, and the pass did not reach it, because it moved the check to the pointer and still ran it every iteration. Two faults of mine came out of the benchmarks printing wrong numbers (11195 and 999999): a pointer access must not also push its index at the load and the store sites. `verify/iv.py` also had a wrong metric, which counted the loop depth with a bare `end` decrement, so an `if` inside a loop reset it; it now counts the multiplies in the innermost loop.

## 0.46 and 0.47: the range of a loop's counter, and a check that is not emitted

`while i < B` means `i` is at most B - 1 inside the body, `while n > 1` means `n` is at least 2. With the literal the counter held at loop entry that is an interval, and `c * x + terms` over an interval is an interval, so an access whose whole range is inside the array needs no check at all. The intervals are `i32`-clamped, so an overflow is never assumed away, and `!x` has no range on purpose. 0.46 read the start from the statement just before the loop; 0.47 keeps a table of the last literal each of four names was assigned, cleared at every loop and after every `if`, so a declaration between the reset and the loop no longer loses the proof.

Measured: `matmul` 9.4 ms to 7.5 ms, 778 to 731 bytes. Gate: `verify/ivrange.py`, 4 cases (a proved row-major loop with no check, an unknown start value keeping one, an index reaching below zero keeping one, and the declaration between the reset and the loop).

## 0.48: a signed halving with a non-negative dividend

A signed `x / 2^k` costs two shifts, an add and a subtraction to fix up a negative dividend, and `x % 2^k` the same. When the intervals say the dividend cannot be negative at that point, the operations are `x >> k` and `x & (2^k - 1)`. The walk stops trusting the intervals once a statement may change a value they are about. Gate: `verify/sign.py`, 3 cases.

It did not help `collatz`: its condition is `n != 1`, which bounds no sign. Closing that row needs a loop invariant (n stays positive through `n / 2` and `3 * n + 1`), which is not written. The honest result is that `collatz` stays at 1.19 to 1.21 times clang.

## 0.49: the same proof for an access with no pointer

`sieve`'s hot loop is `while j < 1000000 { flags[j] = 0; j = j + i }`: the stride is a variable, so there is no pointer, and 0.46 only looked at accesses that had one. A variable-stride pointer is not worth it, because its step is a multiply per iteration, the order of the arithmetic it replaces. Instead the proof is now applied to any index: the start of `j` is `i * i`, an expression the literal table now remembers when it is made of names, literals and `+ - *`, and the interval of `i` comes from the outer loop's `i * i < 1000000`, which bounds `i` by 1000 without inverting anything. The mark lands on the index expression, and `arr_address` skips the check.

Measured: `sieve` 616 to 600 bytes, 50.1 ms to 48.5 ms (0.97 times), 25 interleaved rounds. That is a small gain and it is reported as one. Keep case: a loop with a computed bound the intervals cannot cover (`while j < n * 2` over a 100 element array, starting from `n - 10`) keeps the check and traps at `j = 106`; both compilers emit the same bytes. It is checked by hand, and it is not yet a file in `verify/`. The twelve gates are green, `stage2 == stage3`, and the compiler is 54,068 bytes (52,319 at 0.48).

## 0.50: a dividend a branch proved even needs no sign fixup

`n / 2` for a signed `n` costs two shifts, an add and a subtraction to fix up a negative dividend. Inside `if n % 2 == 0 { n = n / 2 }` the dividend is even, and for an even `n` the arithmetic shift `n >> 1` is exactly the quotient, for either sign, so none of the fixup is needed. The same holds in the else branch of `if n % 2 != 0`, for `x % 2^k == 0` with any k up to 30, and with the literal 0 written on the left. The fact lasts for one branch and dies when the branch assigns the name it is about.

This is where `collatz` was losing: clang emits `n >> 1` and dwasm emitted the fixup, and the difference was five instructions per iteration. It is worth saying plainly that the interprocedural route I had planned was the wrong one. Proving `n > 0` inside `steps` needs `start > 0` and no wrap in `3 * n + 1`, and `i64` wraps in dwasm while `steps(-5)` is a legal call, so no local argument exists; clang can assume it only because signed overflow is undefined in C. The even-dividend rule needs none of that and is sound for every sign.

Measured, 25 interleaved rounds, precompiled, medians, output asserted equal: `collatz` 94.8 ms to 82.8 ms, 490 to 481 bytes, against clang's 79.3 ms, so 1.19x becomes 1.04x. `sieve` and `matmul` are unchanged at 48.2 and 6.3 ms, the same as at 0.49.0 in the same harness. Gate: `verify/even.py`, 6 cases: the halving in the then branch, the same guard read as `!= 0` with the halving in the else branch, a division by 4 under a `% 4 == 0` guard, and three keep cases (no guard, a guard on 2 in front of a division by 4, and a guard broken by an assignment inside the branch). The gate fails on the 0.49.0 compiler in three of its six cases, which is how I know it is looking at the thing it names. The compiler grew from 54,068 to 55,029 bytes.

## 0.51: the loop's branch on the inverted comparison

`while cond { body }` emitted the condition, `i32.eqz` and `br_if`. When the condition is a comparison of two integers, the inverse comparison is the branch condition, so the `eqz` is not needed: `while i < n` branches on `i >= n`. The keep cases are a condition that is not a comparison (a conjunction of two comparisons has no inverse) and a float comparison, where `lt` followed by `eqz` is not `ge` when a NaN is involved.

Measured, and the measurement is the point: every gap kernel is 2 to 6 bytes smaller (collatz 481 to 479, sieve 600 to 595, matmul 731 to 725, fib 430 to 428) and the time does not move. `collatz` 82.8 to 82.8 ms, `sieve` 47.8 to 47.6, `matmul` 6.2 to 6.2 over 25 interleaved rounds with the outputs asserted equal. wasmtime's Cranelift already turns `eqz` followed by a conditional branch into one branch, so the instruction this removes was free at run time. The change is kept for the bytes and for the simpler instruction stream, and it is reported as a size result, not a speed result. Gate: `verify/loopcond.py`, 5 cases, calibrated against a loop-free baseline module, and it fails on the 0.50.0 compiler in three of its five.

## 0.52: a zeroing loop is one memory.fill

The compiler had no way to emit a prefixed opcode. `op()` writes one byte, so `0xFC` followed by a subopcode had no path through the task stream, and the first attempt at this version wrote an illegal opcode and a module that did not validate. So 0.52 starts with `ET_OP2`, a task that writes `0xFC` and then a ULEB subopcode, with the memory index as its own `ET_OP 0` task, in the D compiler and in the Python reference, which has to produce the same bytes.

`while i < N { a[i] = 0; i = i + 1 }`, with `N` a literal, `i` starting at a literal the table still holds, and `0 <= start <= N` inside the array's length, is then one `memory.fill`, and the counter is set to `N` where the loop would have left it. The keep cases are a stored value that is not zero, a start that is not a literal, and a stride that is not one.

Measured on a new kernel, `bench/gap/zero.dw` and its C twin, 25 interleaved rounds, precompiled, medians, output asserted equal: 9.8 ms to 5.5 ms, 0.56 times, and the module 487 to 450 bytes. clang -O2 runs the same kernel in 3.0 ms, so the gap is 1.8 times rather than 3.3. Gate: `verify/fill.py`, 6 cases, three that must become a fill and three that must not. Compiler 56,030 bytes, stage2 == stage3.

## 0.53: a copy loop is one memory.copy

`while i < N { b[i] = a[i]; i = i + 1 }` with the same shape as the fill, the same element size on both sides and `0 <= start <= N` inside both lengths, is one `memory.copy` (`0xFC 0x0A 0x00 0x00`), and the counter is set to `N`.

Measured on `bench/gap/copy.dw` and its C twin, same harness: 13.5 ms to 10.3 ms, and the module 549 to 503 bytes. There is no clang number for this kernel and the absence is the point: clang -O2 lowers the loop to a `memcpy` call, the freestanding build has no libc to link, and wasi-libc's `memcpy` is itself `memory.copy`. Both compilers end at the bulk instruction, so the comparison is the loop against the instruction, not dwasm against clang. Gate: `verify/memcopy.py`, 6 cases, a full copy, a run in the middle and an i64 copy, and three keep cases: a stride of two, a source index that is not the counter, and different element sizes.

## 0.55: a stride-1 sum is an i32x4 reduction

Every rule before this one copied what a C compiler does, because the C compiler had already done the work. This one uses something a C compiler for wasm cannot rely on. clang for wasm32 leaves SIMD off unless the build passes `-msimd128`, so `clang -O2` unrolls the sum loop five ways with scalar loads and never vectorizes it. dwasm owns its target, so the reduction is always available.

`while k < N { s = s + a[k]; k = k + 1 }`, with `N` a literal multiple of four, `k` starting at a literal the table still holds, `a` an i32 array and `s` an i32 accumulator other than `k`, adds four elements an iteration with `v128.load` and `i32x4.add`, and sums the four lanes into `s` at the end. A pointer walks the array, so the loop carries no multiply, and the counter is set to `N` where the loop would have left it. The loop keeps its top test, so a run of zero iterations stays zero iterations.

Measured on a new kernel, `bench/gap/sum.dw` and its C twin, ten passes over a million i32 elements, 51 interleaved rounds, precompiled, medians, output asserted equal:

| build | ms | bytes |
|---|---|---|
| dwasm 0.53.0 | 11.7 | 487 |
| dwasm 0.55.0 | 7.3 | 531 |
| clang -O2 | 8.1 | 1587 |
| clang -O2 -msimd128 | 7.0 | 2591 |

Against my own previous compiler the reduction is 1.59 times faster. Against clang as the table in this file builds it, without `-msimd128`, dwasm is 1.11 times faster on time. Against clang with `-msimd128` it is level and about 4 percent behind, and that is the number to quote: clang can vectorize this loop, it needs a flag, and with the flag it produces a module more than four times the size that runs about as fast. The claim is not that dwasm beats clang here. It is that dwasm reaches the vector instruction without being told to and without a libc.

The cost is stated too. The accumulator needs a `v128` local, and the emitter declares one in every function whether or not one is used, so the compiler grew from 57,069 to 59,042 bytes and every compiled module is two bytes larger. A module with a `v128` local is also a SIMD module: wasmtime and Node run it, `wasm-tools validate` accepts it, and wasm-opt needs `--enable-simd`, which the bench script now passes.

Gate: `verify/simd.py`, 9 cases. Four that must become a reduction: a whole array, a run in the middle, an accumulator that starts at five, and two reductions in a row where the second starts from the literal the first left behind. Five that must not: a bound that is not a multiple of four, a start that is not a literal, an i64 array, a stride of two, and an accumulator that is the counter itself. stage2 == stage3.

## 0.59: division by a constant is a multiply

`x / 7` used to be `i32.div_s`. It is now the magic number multiply a C compiler emits for the same expression: `mulhs(x, M)`, then `q += x` when M is negative, then `q >>= s`, then `q -= x >> 31`, because `mulhs` rounds down and a division here truncates toward zero, so a negative dividend needs one added back. `x % d` is `x - (x / d) * d` on the same quotient. A negative divisor is the positive one with the quotient negated, and its remainder needs no negation, because `x - q*dm` keeps the sign of `x`. A dividend that is a name is read again for each use; any other expression is evaluated once into the temporary local and read back, the same way the shift reduction already worked.

The magic number and the shift are Hacker's Delight's `magic` (`magic.c`) for a positive divisor, worked in i64 so the doubling cannot overflow: every value there is non-negative, so the signed divide is the unsigned one. The first three attempts derived them by hand and all three were wrong. The published function, ported verbatim and checked against the book's own vectors (`magic(3)` = `0x55555556`, s = 0; `magic(7)` = `0x92492493`, s = 2) before anything else, is what works.

What it buys, on `bench/gap/divconst.dw` (`acc = acc + i / 7 + i % 7` for two million i), 31 interleaved rounds, precompiled modules, medians, output asserted equal:

| build | ms | bytes |
|---|---|---|
| dwasm 0.59 | 5.5 | 418 |
| dwasm 0.58 | 10.1 | 382 |
| clang -O2 | 6.5 | 639 |

1.86 times the previous build, and 1.19 times clang -O2 on the same kernel. That is the first kernel in this project where the dwasm build is ahead of clang rather than behind it, and it is one kernel, so it says where the win is, not that dwasm is faster in general. It costs 36 bytes, because a magic multiply is a dozen instructions and `i32.div_s` is one. `pairret`, which divides once per call, goes from 429 to 477 bytes and from 3.0 to 2.8 ms: a size cost and a time null result, and it is reported as one.

An i64 division by a constant is not covered. A 64 bit magic multiply needs the high half of a 128 bit product, which wasm has no instruction for, and that is a separate piece of work.

Two bugs came out of building this. Both are in the 0.58 build and neither is in the new rule:

- The mark the sign walk leaves on a division to say "this dividend cannot be negative" lived in the same node field as the link of a call's argument chain. `band(b / 16, 255)` has the division as the first of two arguments, so its chain link was read as a proof, the sign fixup was dropped, and with `b = -100` the program printed 249 where the answer is 250. The reader now accepts only the two values the walk writes, 1 and 2, and never a node address. `verify/sign.py` keeps the case in both directions, a division and a remainder.
- `verify/copy.py` was named after the Python standard module `copy`, and the gates run with `verify/` first on the path, so `import copy` inside the Python reference compiler loaded the gate instead. It ran a copy test and called `sys.exit`, which quietly ended `verify/check.py` and `verify/floatlit.py` before they had compiled anything. The gate is `verify/memcopy.py` now, and both of those run again: 16 examples and the 250 KB input byte identical, 3,020 float literals.

Gate: `verify/divconst.py`, seven programs. Every divisor from 2 to 40 and 19 more up to 2^31-1, positive and negative, against every dividend from -300 to 300; the boundary dividends as a name, a sum and a product; a dividend the intervals prove cannot be negative; and a control that keeps the divisor in a local and must still contain exactly one `i32.div_s` and one `i32.rem_s`. Each program is compiled by both compilers and the bytes must match, the output is compared against truncating division computed in Python, 85,079 values, and no signed division or remainder may survive in the reduced forms. Conformance 121 accept and 146 reject, 0 failures on both compilers; the fuzz differential is 289 programs byte identical on two seeds; every other gate in `verify/` passes (`verify/limits.py`, which needs more than two minutes, was not run). Compiler 64,034 bytes, stage2 == stage3 under wasmtime and Node.

## 0.63: a loop that fills an array with a literal other than zero is four elements a store

`while i < N { f[i] = 1; i = i + 1 }` was one `i32.store` an element. 0.52 turned the same loop with `f[i] = 0` into a `memory.fill`, because zero repeated is zero bytes, but every other literal stayed a byte loop: `memory.fill` writes one byte value, and 1 in an i32 element is not a repeated byte. Now any literal value is four elements a store: the value is splatted into a v128 and the loop stores 16 bytes an iteration, so the counter advances by four and the body is one store.

Two conditions, both of them about the counter, which the loop leaves at N and which the next loop still has to be able to start from: the elements are i32, and the run length is a multiple of four. A run of 37 elements keeps its loop. Zero still becomes `memory.fill`, which is one call rather than a loop. `-1` written with its sign reaches the splat as the value -1: the stored value there is a negation of a literal and not a literal, so both compilers now unwrap the negation before they look at the value.

Measured on the sieve kernel, 15 interleaved rounds, precompiled, medians, output asserted equal: 87.5 ms and 607 bytes for 0.63, 98.8 ms and 622 bytes for 0.62, 82.9 ms and 828 bytes for clang -O2. The outer loop of that kernel fills a million i32 with 1 ten times, which is the loop this changes: 11% off the previous build, and 5.5% behind clang where it was 19% behind. wasm-opt -O3 on the new module is 497 bytes and 92.5 ms, so the smaller module here is the slower one, and it is reported rather than used.

Gate: `verify/fill.py`, nine cases: a full fill with 1 and with -3, each of which must carry exactly one `v128.store`; a full fill with 0 and an i64 fill, which must carry a `memory.fill`; a run of 37 elements, which must keep its loop; two splat loops over one array, where the second must not touch what is outside its run; a counter whose start is not a literal; and a stride of two. Every case checks the elements through their sum and the counter's final value, byte identity between this compiler and the Python reference, the bytes Node produces, and wasm-tools validate. That gate had not been wired into `tools/gates.py` since 0.52 and now is, so the list is 36.

Conformance 121 accept and 146 reject, 0 failures on both compilers; the fuzz differential is 775 programs byte identical on two seeds, 428 of them with globals, arrays, imports or structs also agreeing with the interpreter; the validator accepts all 140 modules. Compiler 69,736 bytes, stage2 == stage3 under wasmtime and Node.

## 0.62: a call with constant arguments is evaluated at compile time

`print(fib(22))` compiled to a module that computed fib at run time. Now the compiler computes it while it checks the program, and the call becomes the literal 17711, so the module is the one you get by writing the answer in its place: 331 bytes against 379 for 0.61, and clang -O2 on the same source keeps the recursion and takes 633. This is folding, not codegen: no instruction is emitted better, a call is not made.

The rules are the ones the reference interpreter already implements, and both compilers apply them. Value types are i32 and i64 only, and a float anywhere stops the evaluation. Statements are block, let, assign, if, while, return and an expression statement; a print that runs, an array read or write, a two-result let or return, or any other statement stops it. Expressions are literals, names that are locals of the function being evaluated, unary `-` and `!`, every binary operator, a cast between i32 and i64, the five i32 bit built-ins, and a call that is itself evaluable; a global, a struct field, a host import or an unknown name stops it. A division by zero or the minimum value divided by -1 stops it too, so the trap stays in the program and the program traps where it always did. The evaluation follows the control flow, so a function with a `print` in a branch the call never reaches still folds, and one whose print runs does not.

The budget is the honest limit, and it is the same in both compilers: one step per statement and per expression node plus one per loop iteration, 1,000,000 steps, 64 nested calls and 200 nested nodes per call site. A recursion deeper than 64 calls does not fold at all, so `count(3000000, 0)` written as a tail-recursive function, which clang does fold, is still computed at run time here; the same loop written as a `while` loop folds up to about 300,000 iterations.

Measured on `bench/gap/ceval.dw`, 15 interleaved rounds, precompiled, medians, output asserted equal: 3.0 ms and 331 bytes for 0.62, 3.0 ms and 379 bytes for 0.61, 2.9 ms and 633 bytes for clang -O2. The time is a null result and it is reported as one, because the budget caps what can be evaluated at about a million steps and a million steps of this arithmetic is under a millisecond of run time, so what is left is process start on all four builds. The size result is real. Compiling that kernel costs 13 ms against 4 ms, which is 57,313 calls evaluated at about 160 ns per step.

Gate: `verify/ceval.py`. Eight folds, each of which must leave byte for byte the module of the same program with the answer written in place of the call, so the call and the function nothing calls any more are both gone; six refusals, a print that runs, an array write, a global read, a float, a two-result call and a call over the budget, each of which must still call the function and print exactly what the same program prints with the argument in a variable; a division by zero that must still trap; a call that cannot finish, which must not hang the compiler and must leave the loop in the module; and 26 values of a recursive function checked against the reference interpreter and against the same program with the call left in. Every program is compiled by both compilers and the bytes must match.

Two gates that assert a module shape this changes, `verify/inline.py` and `verify/deadfn.py`, pass their arguments in a variable in the cases that must keep their call, so the evaluation cannot fold the call first and hide what those passes do.

Conformance 121 accept and 146 reject, 0 failures on both compilers; the fuzz differential is 775 programs byte identical on two seeds, 428 of them with globals, arrays, imports or structs also agreeing with the interpreter. Compiler 69,457 bytes, stage2 == stage3 under wasmtime and Node.

## 0.61: a pointer walk for a loop whose step is a variable

The sieve inner loop is `while j < N { flags[j] = 0; j = j + i; }`. The step is `i`, which the loop never assigns, but the pointer pass of 0.44 only fires on a literal step, so every iteration recomputed the element address from the index. The step times the element size is now computed once before the loop into a local of its own and the body is one add per element.

Measured on the sieve kernel, 25 interleaved rounds, precompiled, medians, output asserted equal: 48.1 ms and 622 bytes against 47.8 ms and 597 bytes for 0.60. A null time result, 25 bytes larger, and it is reported as one. The body still advances the counter as well as the pointer, because the counter is read after the loop, so the loop does not get shorter. Removing the counter needs the condition rewritten to an end-pointer compare, which is sound only when the counter is dead after the loop, and neither compiler has a liveness analysis. That was built as an experiment in the Python reference and measured at one percent, inside this machine's drift, so it was reverted instead of being written twice.

Gate: `verify/ivstep.py`, two programs, byte identical in both compilers, the output against the arithmetic in the gate, and the innermost loop body must carry no `i32.shl` and at most two `i32.add`.

## 0.60: one quotient for a division and a remainder

`x / 7 + x % 7` computed the magic multiply twice. Both come from one quotient, and a statement that asks for both now pays for one: the division leaves it in the i32 temporary local, the remainder reads it back and multiplies it back out, and a second division of the same name by the same constant divisor reads it too. `(x / 7) * (x % 7)` and `x % 7 + x / 7` are one quotient in either order.

It is sound only while that local still holds the quotient, so every other writer of it drops the entry: a commoned pair's tee, a power-of-two division whose dividend is not a name, an array index that is not a name, and the start of every statement, because a branch may skip the store. A call cannot change a local, so a quotient survives one.

Measured on `bench/gap/divconst.dw`, 25 interleaved rounds, precompiled, medians, output asserted equal: 5.6 ms before and 5.6 ms after, 418 bytes to 402. No time change, and it is reported as a size result rather than a speed one; that kernel is not multiply-bound.

Gate: `verify/divshare.py`, six programs (`share`, `twin`, `product`, `reverse`, `hazards`, `plain`), each compiled by the compiler in D and by the Python reference and required to be the same bytes, run and compared against the arithmetic computed in Python, with exact `i64.mul` counts: one per statement when the quotient is shared, two when it cannot be, and nine in the hazards program, where four different writers of the temporary each cost a second one. The hazards program found the one bug in this version: an array index that is not a name is written into the temporary in the middle of the emitter and not as a task, so the entry survived it and `acc + a[(x / 13) + 4] + x % 13` read the index back as the quotient. It printed -8919 where the answer is 1585. The fix drops the entry where the index is written, and both compilers agree again.

Conformance 121 accept and 146 reject, 0 failures on both compilers. Compiler 64,483 bytes, stage2 == stage3 under wasmtime and Node.

Two gates that `tools/ddc.py` had been failing in front of, so they had not run since 0.55, are failing now for reasons that predate this version, and both are recorded rather than fixed:

- `tools/ddc.py` reproduces the 0.5.0 seed with the Python compiler, folding off, and gets 17,789 bytes against the Rust seed's 17,852. It is false at v0.58.0 as well, so it is not this rule. The `A == B == C` line of that gate is true: the Python compiler, the compiler compiled by itself on wasmtime and on Node, and `dist/dwc.wasm` are the same 64,483 bytes.
- `validator/check.py` reports `opcode outside the subset` for 13 modules, among them the three switch examples and `gcd` and `collatz`. The subset list in the validator has not kept up with the opcodes 0.56 to 0.59 emit.
- `verify/recipe.sh` gets an empty module from the wasmer runner and so reports a mismatch; wasmtime and Node agree on the same hash, so that is the host runner and not the compiler.

## 0.58: a tail call

`return f(args);` where `f` is a function with exactly this function's result types is one `return_call`, the wasm tail-call extension: `f` reuses the caller's frame, so a loop written as a recursive call runs in constant stack. Nothing new to write, and nothing to opt into. A call that is not in tail position, `return f(n - 1) + 1`, stays a call and a return, and a callee the inliner can fold is still folded, because folding it away is cheaper than calling it.

What it buys is depth. `count(200000, 0)` written as a tail-recursive function runs and prints the right number; the same loop written as `return 0 + count(...)` traps, because 200000 real frames do not fit. That is the whole point of the feature and it is the case the gate checks.

What it does not buy is speed, and this is the honest part. On 3,000,000 iterations, 25 interleaved rounds, precompiled, medians, output asserted equal:

| build | ms | bytes |
|---|---|---|
| tail call, dwasm 0.58 | 7.5 | 381 |
| the same loop written with while, dwasm 0.58 | 4.3 | 373 |
| clang -O2, which turns the recursion into a loop | 3.2 | 456 |

A `return_call` here costs 1.74 times the equivalent `while` loop in my own compiler. wasmtime does not make the tail call free, and a compiler that can see the loop should write the loop. So the feature is for the programs that need unbounded depth, not a way to make recursion fast, and the README says so rather than quoting the trap-free run as a win. Against clang the `while` loop is 1.34 times slower, which is the same gap as the rest of this table.

Gate: `verify/tailcall.py`, 6 cases. Three that must emit `return_call` (a 60000-deep countdown, a void tail call, two functions calling each other 100000 times) and two that must not (a call that is not in tail position, a plain call statement), each checked for byte identity between the two compilers, a validating module, the expected output, and the presence or absence of `return_call` in the printed module. The sixth case builds the same loop without the tail call and checks that it traps, which is what the feature is for. Conformance 121 accept and 146 reject, 0 failures on both compilers, and all 21 gates green.

## 0.57: a function can return two values

`fn divmod(a: i32, b: i32) -> i32, i32 { return a / b, a % b; }` declares two results and returns both. `let q, r = divmod(17, 5);` binds them in order, and `divmod(17, 5);` on its own drops both. Anywhere else a two-result call is an error, because one of the values would be lost: in an expression, as an argument, in a condition or inside `print`. A function with two results cannot be `main` and is never inlined.

The pair travels on the operand stack. The function's type in the type section carries two results, which is the wasm multi-value extension, and nothing is written to memory to get it back. The only other cost is that the second name's slot has to be declared like any other local.

Measured on two new kernels, 25 and 31 interleaved rounds, precompiled, medians, outputs asserted equal, dwasm 0.57 against dwasm 0.57 on the same program written to pass the pair through a two-element array instead, plus clang -O2 as the outside number:

| kernel | pair, 0.57 | array, 0.57 | clang -O2 |
|---|---|---|---|
| divmod over 100k values | 3.1 ms, 429 bytes | 3.1 ms, 497 bytes | 2.9 ms, 619 bytes |
| fib2(24), recursive | 2.7 ms, 406 bytes | 2.8 ms, 483 bytes | 2.7 ms, 844 bytes |

Time is a null result and it is reported as one: the array round trip is two stores and two loads to the same cache line, and that costs nothing measurable here. Size is where it shows, 68 to 77 bytes, because the pair never goes to memory. And the outside number is worth reading carefully: clang -O2 for wasm32 does not use multi-value for this, even with `-mmultivalue`, its module still loads the struct fields back out of memory. dwasm is the only build in that table that returns the pair without memory, and it is the smallest of the three.

Gate: `verify/pairret.py`, 13 cases. Six that must work (a pair used in a loop, a pair bound once, two results of different types, a pair call as a statement, a pair returned from inside a branch, a pair carried through a second function), each checked for byte identity between the two compilers, a validating module, the printed output and a function type with two results; and seven that must be rejected (a pair call in an expression, as an argument, two values from a one-value function, one value from a two-value function, two names on a one-value call, two names on an expression, `main` with two results). Conformance still 121 accept and 146 reject, 0 failures on both compilers, and the other 19 gates are green, including `verify/imports_many.py`, whose independent validator now knows the `v128` local that 0.55 added to every function.

## 0.56: switch, and a chain of comparisons becomes one br_table

`switch x { case 0 { ... } case 1 { ... } else { ... } }` is part of the language now. The subject is a name, the labels are integer literals without a sign, they must be distinct, and the statement means the chain it is written as, `if x == 0 { ... } else { if x == 1 { ... } else { ... } }`. Both compilers build that chain, so the meaning is the chain's meaning and nothing else, and the interpreter needed no change at all.

The wasm side is where this earns its place: a chain of `x == literal` comparisons on one name becomes one `br_table` when at least three cases have labels inside a table of at most 64 slots and the table is at most four times the number of cases. A hole in the table branches to the else part, and a chain with no else part branches past the switch. Everything else stays a chain, so a two-case switch and labels a hundred apart compile exactly as written.

Measured on two new kernels, 31 interleaved rounds, precompiled, medians, outputs asserted equal, dwasm 0.56 against dwasm 0.53.0 on the same if-chain source, which is the version before the table:

| kernel | chain, 0.53.0 | table, 0.56 | clang -O2 |
|---|---|---|---|
| dispatch, 8 cases | 7.3 ms | 7.6 ms | 4.0 ms |
| dispatch32, 32 cases | 10.3 ms | 9.4 ms | 4.5 ms |

Eight cases is a null result and it is reported as one: the chain is not what costs there, and 7.3 against 7.6 ms is inside this machine's drift. Thirty-two cases is 1.10 times, because the chain averages sixteen comparisons an element and the table is one comparison and one indirect branch. clang is about twice as fast on both and not with a table: its module contains no `br_table` at all, because it recognises the whole dispatch as arithmetic and removes the branch. That is a better optimisation than the one this version adds, and the gap it leaves is the honest size of what is still missing here.

Gate: `verify/switch.py`, 15 cases: six that must become a table (a dense switch in a loop, a hole, no else part, labels that do not start at zero, a switch inside an if inside a loop, a let inside a case body), three that must stay a chain (two cases, labels too far apart, an unbraced else if), and six that must be rejected (a literal subject, a duplicate label, no case at all, a negative label, a case without a body, an unclosed switch). Conformance grew to 121 accept and 146 reject, 0 failures on both compilers. The specification has the statement, its equivalence to the chain and the table rule. Compiler 60,939 bytes, stage2 == stage3.

## Where dwasm stands against clang, measured 2025-08-19

Seven kernels in `bench/gap/`, dwasm 0.51.0 against clang 18.1.2 (wasi-sdk 24) -O2 and wasm-opt 119, 25 interleaved rounds, medians of `wasmtime run --allow-precompiled` on modules compiled once up front, so the number is execution and process start rather than compilation. All six builds print identical output on every kernel, and the raw data is in `bench/gap/raw.json` with the table in `bench/gap/GAP.md`.

| kernel | dwasm bytes | clang -O2 bytes | dwasm ms | clang -O2 ms | dwasm is | at 0.41.0 |
|---|---|---|---|---|---|---|
| fib | 428 | 434 | 77.3 | 3.6 | not a comparison | 16.5x slower |
| collatz | 479 | 762 | 83.6 | 81.1 | 1.03x slower | 1.47x slower |
| primes | 446 | 585 | 27.8 | 26.5 | 1.05x slower | 1.05x slower |
| gcd | 443 | 647 | 127.1 | 114.9 | 1.11x slower | 1.11x slower |
| sieve | 595 | 813 | 46.8 | 40.8 | 1.15x slower | 1.19x slower |
| matmul | 725 | 1393 | 6.3 | 5.2 | 1.21x slower | 1.40x slower |
| float | 435 | 684 | 50.8 | 50.4 | 1.01x, level | 1.00x, level |

The module is smaller than clang's in all seven, by between 1 percent (fib, 428 against 434) and 48 percent (matmul, 725 against 1393), because clang links its own runtime and dwasm emits only the print helpers a program uses. The time is where the gap is, and one row must not be read as code generation. `fib` has no loop at all in clang's module: clang -O2 evaluates the whole kernel at compile time, because the inner loop does not depend on the outer counter, so 77.3 ms against 3.6 ms compares dwasm's loop with a constant. The honest comparisons are the other six: level on `float` (1.01), 1.03 on `collatz`, 1.05 on `primes`, 1.11 on `gcd`, 1.15 on `sieve` and 1.21 on `matmul`.

The machine is one shared CPU and the short kernels drift between runs: `matmul` runs in 6 ms and has read 1.15, 1.19 and 1.21 across three passes, and `sieve` has read 1.16, 1.21 and 1.15 against clang's 39.9 to 42.7 ms, so read those two rows as a band, not as a trend. What is solid is the direction over the series: `collatz` went from 1.47 to 1.03 through the remainder, select, range and even-dividend rules, and `matmul` from 1.40 to about 1.19 through the pointer pass and its range proof. wasm-opt -O3 over dwasm's own output makes `fib` and `sieve` slower and leaves the rest within 2 percent.


Earlier numbers in this file were measured with `wasmtime run` on a `.wasm` file, which compiles the module inside the measurement. That inflated every variant by a different amount and is no longer used; the numbers above and in `bench/gap/GAP.md` are execution only.

