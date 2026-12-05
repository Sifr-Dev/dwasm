# Verifying a build

What you can check, and what each check does not prove.

1. `make prove` (about 6 s here). Rebuilds the Rust compiler from the git tag `v0.5.0-rust` with
   `cargo build --release --offline`, compiles the 0.5.0 D compiler source with it, and compares
   with `seed/dwc-0.5.0.wasm`. Then the seed builds the current compiler in three stages on
   wasmtime and on Node; stage 2 must equal stage 3, both hosts must agree, and the result must
   equal `dist/dwc.wasm`.
2. `sh verify/recipe.sh file.dw` compiles a file with every installed runtime and compares the sha256 of
   the output. Plain commands: `wasmtime run dist/dwc.wasm < file.dw | sha256sum`, or
   `node host/run_stdio.mjs dist/dwc.wasm < file.dw | sha256sum`, or `python3 host/run_wasmer.py dist/dwc.wasm < file.dw | sha256sum` (or `wasmer run` with the CLI).
3. `web/index.html` shows the sha256 of the source, of the output and of the compiler, computed in the page.
4. `node verify/hostile.mjs` feeds hostile input to the compiler with only fd_read and fd_write available.

## The trusted base, stated plainly

- The seed: 17,852 bytes, 102 functions, imports only `fd_write` and `fd_read`. It is reproduced from
  2,213 lines of Rust (74,492 bytes, `src/main.rs` at `v0.5.0-rust`), so the seed is not a blob you have
  to believe, but the Rust toolchain (rustc 1.100.1 here) and the OS are trusted.
- The seed route alone is not diverse double-compiling: both routes start at the same Rust source and the chain after the
  seed is one compiler building itself. Since 0.12 the Python compiler (`reference/`) compiles the whole language, including
  the compiler, and `make ddc` checks that it gives the same bytes; it was written by the same author as a match for the D
  compiler (see README, 0.12). What `make prove` shows by itself: the committed seed is the Rust compiler's output, and the self-hosted
  compiler is a fixpoint.
- The runtime (wasmtime, Node, Chrome), the hash tool and the browser's SubtleCrypto are trusted.
- A compiler trojan that survives a fixpoint is possible in principle when the seed is hostile. That is why the seed is rebuilt from source here.
- wasmer: the CLI is not installed here. The recipe's wasmer line runs the wasmer engine through its Python embedding (wasmer 1.1.0, cranelift, `host/run_wasmer.py`), so it checks the engine, not the CLI.
