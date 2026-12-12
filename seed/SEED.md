# The seed

`dwc-0.5.0.wasm` is the compiler written in D, compiled once, as a WebAssembly module. It is
what starts the bootstrap: the seed compiles `compiler/dwc.dw`, and from there the compiler
builds itself.

Where it came from, plainly: versions 0.1 to 0.5 of this project had a compiler written in
Rust (`dwasm-rs`). In 0.5.0 that compiler built the D compiler for the first time. This file
is that build, stage 2 of the 0.5.0 bootstrap, byte for byte the same as stage 1 and stage 3.
This checkout includes the seed binary. The Rust compiler source and the `v0.5.0-rust` tag are unavailable here.

    sha256  bcf21b0151a050a3ef02e1c09b5a1db1ab84f21d4dca720f35774a64e87f6337
    size    17852 bytes

The seed compiles i32 and i64 programs only. It is replaced by the output of the bootstrap
in `dist/dwc.wasm`, which is checked in too. The seed stays so that a fresh checkout can
rebuild everything with nothing but a WebAssembly runtime and Python.
