# dwasm: a small self-hosting compiler to WebAssembly, checked by a second compiler, a validator and fuzzing

Mohamed Salahy, Salahy@tutanota.com. Draft write-up of the dwasm project, version v0.33.0. MIT licence.

This is a project report, not a peer reviewed paper. Every number below is filled in by `python3 tools/make_paper.py` from files in this repository (sizes of built artifacts, counts of test files, the raw benchmark samples), so the text cannot drift from the data. Claims that depend on a machine say so.

## Abstract

dwasm is a compiler for a small imperative language, D, with `i32`, `i64` and `f64`, functions, integer and float arithmetic, strings as literal addresses, constants, globals, checked arrays, host imports and exports. It is written in D itself and compiles to WebAssembly in one pass with no intermediate form. The compiler is 34,925 bytes of WebAssembly. Since 0.19 the language gained single-instance structs (0.20), the compiler gained integer constant folding in both implementations (0.21), and a Lean 4.15.0 model of the folder was proved sound (0.22). It is bootstrapped from a 17,852 byte seed that is reproduced from a Rust compiler, and a second compiler written in Python for the same language compiles the compiler to the same bytes. A WebAssembly validator, also written in D and compiled by dwasm (7,853 bytes), runs next to it in a browser page. We report what these checks establish and what they do not, three of our own earlier claims that did not survive a second look, and two bugs that the tests found in our own validator and compiler.

## 1. Background and prior art

- Trusting trust and diverse double compiling: Thompson's attack, and Wheeler's defence, which compiles the compiler source with a second, independent compiler and compares the result bit for bit (https://dwheeler.com/trusting-trust/, https://arxiv.org/abs/1004.5548).
- Bootstrappable builds: source bootstraps from a tiny auditable binary (https://bootstrappable.org/, https://github.com/oriansj/stage0/).
- A wasm file as a bootstrap seed: Zig has shipped one since 2022 (https://ziglang.org/news/goodbye-cpp/, https://github.com/ziglang/zig/pull/13560).

dwasm adds nothing new to these ideas. What it offers is a small, complete, runnable instance of them, in a browser sized artifact, with the checks scripted.

## 2. The language and the compiler

The language is specified in `docs/SPEC.md` (grammar, typing, semantics, error model, limits, known gaps). The specification was written from the two compilers, so it describes them, and nobody outside the project has reviewed it. The compiler has 9 source files and 5,179 lines of D. It keeps its whole state in linear memory (the language had no arrays when it was first written), uses an explicit work stack instead of host recursion so nesting depth does not hit the host stack, and writes the module directly. Float literals are converted exactly with integer arithmetic only.

## 3. The bootstrap chain

1. A Rust compiler (git tag `v0.5.0-rust`) compiles the 0.5.0 D compiler to the seed (17,852 bytes).
2. The seed compiles the current compiler (stage 1), stage 1 compiles it again (stage 2), stage 2 compiles it again (stage 3). The compiler is called self-hosted only because stage 2 equals stage 3 byte for byte, on wasmtime and on Node.
3. The Python compiler (`reference/`, 2,354 lines, no WebAssembly and no D) compiles the same source and gives the same bytes. `make ddc` checks this. This is diverse double compiling for the compiler stage, with a limit we cannot remove: one author wrote both, and the D compiler was built to match the Python one, so they share a language definition and design choices.

Trusted and not checked: the Rust toolchain, CPython, the OS, the runtimes (wasmtime, Node, Chrome), the hash tool.

## 4. How correctness is checked

| check | what it compares | what it cannot show |
|---|---|---|
| stage 2 equals stage 3 | the compiler with itself | a bug that the compiler reproduces faithfully |
| D against Python, byte for byte | two compilers on the same input | a mistake in the shared language definition |
| conformance suite (113 accept, 141 reject programs) | outputs written by hand from the specification, run on wasmtime | anything the cases do not exercise |
| mutation check (48 mutations of the Python compiler) | whether the suite notices a broken compiler | mutations nobody thought of; the suite was tuned after survivors were seen, and this is said where it happened |
| differential fuzzing | D against Python bytes, and an independent interpreter against wasmtime on output and traps | programs the generators cannot produce |
| `wv`, a validator in D, against wasm-tools 1.219.1 on mutated modules | validity verdicts | `wv` covers only the subset the compiler emits; a rejection is not a claim of invalidity |
| `make prove`, `verify/chrome.py` | the whole chain, and the browser page | the browser is trusted |

Every module the compiler produces in the tests is also accepted by `wasm-tools validate`, and by `wv`.

## 5. Results

Sizes, from this tree: `dwc.wasm` 34,925 bytes, seed 17,852 bytes, `wv.wasm` 7,853 bytes.

Compile speed (docs/BENCHMARKS.md, raw samples in `bench/raw/clean61.json`, 61 rounds, one input of 250,064 bytes of D, one shared 1 CPU machine, so absolute figures are machine dependent). Medians: dwasm on wasmtime 14.70 ms, wasm-tools parse on the same program as text 18.51 ms (ratio 1.26), wat2wasm 23.51 ms. The inputs are the same program in two syntaxes, so the work is alike and the output bytes are not (84,409 and 83,866). The comparison says what these tools cost for a job of this size, not that D is easier to parse, and D is a much smaller language than any tool named. AssemblyScript (asc -O0) took 1,824 ms in the separate 31 round run `bench/raw/run1.json` (8 samples), so that figure is less firm; it does a different job (it includes a type checker and a full pipeline for a larger language).

## 6. Where our own claims were wrong

These results contradicted earlier statements in this project's own README, or found bugs in its own tools. They are the part of the report we trust most.

1. "About 1.6 times quicker than wasm-tools" held on a quiet machine and not on the slower one used for the final runs, where the ratio is 1.26.
2. "Tie with 0.6.0" turned out to be about 9 percent slower as a plain module (startup, because the module grew) and a tie when precompiled.
3. The validator's "0 unsound mutants in 5 seeds" was true of those seeds, not of the validator. A new seed found a module with a malformed last byte in a 10 byte LEB128 constant that `wv` accepted and wasm-tools rejected. It is fixed and the seeds were rerun.
4. A stress test with 127 or more host imports found that the print helpers in the compiler had their call index written as one byte. It is fixed and the test is part of `make verify`.

5. Structs (0.20): a note in `docs/limits.md` blamed the name buffer for the limit at 200,000 field accesses. That was a guess. Measured, the 2 MiB code buffer refuses the program first, and plain array accesses hit it too. The note was corrected.
6. Constant folding (0.21): once folding existed, the 0.5.0 seed check in `make ddc` failed, because the seed predates folding. The Python compiler now has a switch that `tools/ddc.py` turns off for that one compile. A stale `web/dwc.wasm` was also caught by the Chrome check (26 differences until refreshed).
7. Lean model (0.22): the soundness theorem is about a hand-written model of the folder, not about the D or Python source. The four wrap lemmas depend on the CaDiCaL SAT solver through `bv_decide` (`Lean.ofReduceBool`). The model is linked to the compilers by tests only (`verify/fold.py`, `verify/leanfold.py`).
8. Identity rewrites (`x + 0` and similar): the gate passed and the gain did not. Over 128 programs the output shrank by 27 bytes (168,650 to 168,623) while the compiler grew by 257 bytes, so the pass was not kept. The patch is in `experiments/identity-rewrites/`.

A limit stated from the start, not a correction: the seed route alone is not diverse double compiling, since both routes begin at one Rust source. The independent Python compiler was added to supply the second route.

## 7. Limits

- One author, one machine for timings, one reference implementation in Python written beside the D compiler.
- The interpreter used for semantic checks knows only the six test host functions.
- Strings are addresses of literals. Structs are single static instances with `i32` or `i64` fields, no struct values and no arrays of structs. The only optimization is integer constant folding; there is no dead code removal and no run-time measurement of it.
- Proved (Lean 4.15.0, `lean/Fold.lean`): the model of the folder never answers where WebAssembly would trap and gives the WebAssembly value; the i64-then-wrap computation of i32 add, sub, mul and neg equals the 32-bit operation. Tested, not proved: that the D and Python folders implement the model (`verify/fold.py`, `verify/leanfold.py`), that the compilers agree byte for byte (conformance, fuzz, DDC), that the output validates (wasm-tools, the D validator, Chrome). Not covered: the parser, the type checker, emitted bytes in general, the Lean compiler and the SAT solver, and any program outside what the generators produce.
- No claim is made about the language beyond the programs the suites and generators contain.

## 8. Reproduce

```
make verify                      # everything, about one minute
make prove                       # the bootstrap chain from the Rust tag
python3 verify/chrome.py         # the browser page, needs google-chrome
python3 tools/make_paper.py      # regenerates this file from the data
```
