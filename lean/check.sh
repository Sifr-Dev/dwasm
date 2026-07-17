#!/bin/sh
# Needs Lean 4.15.0 on PATH (core only, no Mathlib). Prints the axioms the main theorems rely on.
cd "$(dirname "$0")" && cp Fold.lean /tmp/FoldCheck.lean && printf 'open DFold in\n#print axioms fold_sound\nopen DFold in\n#print axioms add64\n' >> /tmp/FoldCheck.lean && lean --version && lean /tmp/FoldCheck.lean
