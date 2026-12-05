# Identity rewrites: tried, measured, not kept

The patch (`identity-rewrites.patch`, against v0.22.0) rewrites `x + 0`, `0 + x`, `x - 0`, `x * 1`, `1 * x` and `x / 1` to `x` for `i32` and `i64`
in both compilers. `ident.py` is its gate (random expressions, literals inline against literals in locals, run on edge values,
D against Python bytes) and passed (seeds 1 and 2, 900 programs, 0 failures; mutants `x % 1 -> x` and `0 - x -> x` were caught).
`ident_basic` and `ident_keeps_trap` are two conformance cases with hand-worked outputs.

Measured over 128 programs (examples, conformance, benchmarks, the compiler): 168,650 bytes without the pass, 168,623 with it, 3 programs changed.
The compiler grew from 31,778 to 32,035 bytes. The self-compile output did not change at all. A saving of 27 bytes for 257 more bytes of
compiler is not a win, so the pass is not in the compiler. To try it: `git apply` the patch, `make bootstrap`, `python3 experiments/identity-rewrites/ident.py 1 100`.
