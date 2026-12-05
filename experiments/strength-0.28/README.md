# Strength reduction with a non-variable dividend (0.28 attempt, not landed)

State: the Python compiler reduces `(a + b) / 2` and `(a + b) % 2` correctly (checked by hand: `(5 + 3) / 2` prints 4,
`(5 * 3) % 4` prints 3, and the emitted sequence is `expr; local.tee t; local.get t; ...`). The D compiler produces the same bytes
for that test but not for the whole compiler: diverse double compiling reports A != B == C on `compiler/dwc.dw`, and the extended
gate `strength.py` here fails 34 of 60 programs, including cases on the variable dividend path that were green in 0.27.0, so the
D port has a bug that the small test does not show. The tree is left at v0.27.0 and this directory keeps the attempt.

`compiler.patch` is the diff of the attempt (new task codes ET_TEE, ET_TGET, ET_I64 in the D emitter, the rewritten `em_pow2`, the
condition change from "the dividend is a variable" to "the dividend is not a literal", and the matching Python change).
`strength.py` is the extended gate: it adds the five dividend forms (variable, sum, product, call, array element) and, the part that
was missing, asserts with `wasm-tools print` that a literal power of two leaves no signed division or remainder in the module while
the divisor-in-a-local form has exactly one. Run it from the repository root: `python3 experiments/strength-0.28/strength.py 1 60`.

Next step: the mismatch is in the D emitter, not in the rule. Compare the module the D compiler emits for `compiler/dwc.dw` with the
Python one (both are 33,053 bytes on the small test, so diff them where they differ), and check the variable-dividend path first,
since 0.27.0 reduced those correctly and the attempt does not.
