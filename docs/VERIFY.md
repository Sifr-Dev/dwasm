# Verifying a build

What you can check from this checkout, and what each check proves.

1. `make prove`. Verifies the committed seed SHA-256, then builds the current
   compiler from that seed in three stages on wasmtime and on Node. Stage 2
   must equal stage 3, both hosts must agree, and the final result must equal
   `dist/dwc.wasm`. `make ddc` (run by `make prove`) additionally checks that
   the independent Python compiler in `reference/` produces the same bytes.
2. `sh verify/recipe.sh file.dw` compiles a file with every installed runtime and compares the sha256 of
   the output. Plain commands: `wasmtime run dist/dwc.wasm < file.dw | sha256sum`, or
   `node host/run_stdio.mjs dist/dwc.wasm < file.dw | sha256sum`, or `python3 host/run_wasmer.py dist/dwc.wasm < file.dw | sha256sum` (or `wasmer run` with the CLI).
3. `web/index.html` shows the sha256 of the source, of the output and of the compiler, computed in the page.
4. `node verify/hostile.mjs` feeds hostile input to the compiler with only fd_read and fd_write available.

## The trusted base, stated plainly

- The seed: 17,852 bytes, 102 functions, imports only `fd_write` and `fd_read`.
  Verify it with `sha256sum seed/dwc-0.5.0.wasm`; the expected value is
  `bcf21b0151a050a3ef02e1c09b5a1db1ab84f21d4dca720f35774a64e87f6337`.
  The Rust compiler that originally produced the seed is not included in this
  checkout, so the original Rust build cannot be reproduced here.
- `make prove` shows that the committed seed reproduces the current compiler as
  a fixpoint. `make ddc` adds diverse double-compiling: the Python reference
  compiler and the D compiler produce the same output (they share an author and
  the language definition, so this is not an independent specification review).
- The runtime (wasmtime, Node, Chrome), the hash tool and the browser's SubtleCrypto are trusted.
- A compiler trojan that survives a fixpoint is possible in principle when the seed is hostile; the checksum and double-compilation checks are the available guardrails in this checkout.
- wasmer: the CLI is not installed here. The recipe's wasmer line runs the wasmer engine through its Python embedding (wasmer 1.1.0, cranelift, `host/run_wasmer.py`), so it checks the engine, not the CLI.
