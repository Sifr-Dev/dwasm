# dwasm against clang and wasm-opt

Versions: clang version 18.1.2-wasi-sdk (https://github.com/llvm/llvm-project 26a1d6601d727a96f4301d0d8647b5a42760ae0c); wasm-opt version 119 (version_119); wasmtime 27.0.0 (8eefa236f 2025-01-06); dwasm v0.68.0 (28d028a). Machine: 1 CPUs, shared. 15 interleaved rounds, median of `wasmtime run --allow-precompiled` wall time on modules compiled once up front, so the measurement is execution and process start, not compilation (ms). Sizes are whole modules in bytes, unstripped; the C builds are freestanding (`-nostdlib`, own `print` over WASI `fd_write`), the D builds include dwasm's own print helpers. All six builds print identical output for every program (checked: sieve 784980, matmul 17996400).

The three tables below were re-measured on 2025-08-19 at tag v0.68.0. The determinism table after them is older and
says so.

## Size (bytes)

| program | dwasm | dwasm + wasm-opt -O2 | dwasm + wasm-opt -O3 | clang -O0 | clang -O2 | clang -O2 + wasm-opt -O3 |
|---|---|---|---|---|---|---|
| sieve | 642 | 508 | 497 | 1767 | 826 | 723 |
| matmul | 846 | 655 | 652 | 2023 | 1407 | 1251 |

## Run time (ms, median)

| program | dwasm | dwasm + wasm-opt -O2 | dwasm + wasm-opt -O3 | clang -O0 | clang -O2 | clang -O2 + wasm-opt -O3 |
|---|---|---|---|---|---|---|
| sieve | 43.1 | 44.1 | 44.3 | 113.3 | 40.3 | 40.5 |
| matmul | 4.9 | 5.7 | 5.7 | 8.7 | 4.5 | 4.6 |

## Run time relative to dwasm (below 1 means faster than dwasm)

| program | dwasm + wasm-opt -O2 | dwasm + wasm-opt -O3 | clang -O0 | clang -O2 | clang -O2 + wasm-opt -O3 |
|---|---|---|---|---|---|
| sieve | 1.02 | 1.03 | 2.63 | 0.94 | 0.94 |
| matmul | 1.16 | 1.16 | 1.78 | 0.92 | 0.94 |

## Determinism (identical sha256 to the first build, builds per variant)

Same run as the size table above: dwasm v0.60.0, not re-measured since.

| condition | builds | dwasm | dwasm + wasm-opt -O2 | dwasm + wasm-opt -O3 | clang -O0 | clang -O2 | clang -O2 + wasm-opt -O3 |
|---|---|---|---|---|---|---|---|
| repeat x5 | 10 | 10 | 10 | 10 | 10 | 10 | 10 |
| other cwd and source path | 2 | 2 | 2 | 2 | 2 | 2 | 2 |
| empty environment | 2 | 2 | 2 | 2 | 2 | 2 | 2 |
| TZ and LANG changed | 2 | 2 | 2 | 2 | 2 | 2 | 2 |

## 0.66 kernels: a byte scan and an f64 stencil against clang -O2

The 0.66 column was measured on the 0.66 build. The 0.68 column in the third table below was measured on 2025-08-19 at tag
v0.68.0, so those two rows are current; the middle column is what the same kernels measured before the vector paths.

Both kernels compute the same answer as clang, byte for byte of output, and both were timed with `ab.py` (precompiled
modules, five interleaved rounds, median, `wasmtime run --allow-precompiled`), clang built with `-O2 -msimd128` and
`-Wl,--export=_start` so the module actually runs (without that export a clang module prints nothing and times as a no-op).

| kernel | what it does | dwasm 0.66 | clang -O2 | ratio |
| --- | --- | --- | --- | --- |
| bytescan | fill 1,000,000 u8, then 20 passes counting bytes >= 128 | 21.0 ms | 8.3 ms | 2.5x |
| stencil | fill 1,000,000 f64, then 10 passes of `b[i] = a[i-1] + 2*a[i] + a[i+1]`, then a sum | 26.9 ms | 17.6 ms | 1.5x |

The byte scan is the bigger gap: clang vectorises the compare and the count with i8x16 and a widening reduction, and the
compiler has no vector path for a byte array at all, so each byte is a load, a compare and an add. The stencil is closer
because its inner body is three f64 loads, two multiplies and two adds with no vector form in either build at this size.

### 0.67: the byte scan after the i8x16 path

The count shape now compiles to a vector loop: sixteen bytes an iteration, `v128.load`, `i8x16.splat` of the threshold,
`i8x16.ge_u`, `v128.and` with ones, the two pairwise widening steps and `i32x4.add` into a v128 accumulator, with the four
lanes summed at the end. Same kernel, same answer, five interleaved precompiled rounds, medians:

| kernel | dwasm 0.66 | dwasm 0.67 | clang -O2 |
| --- | --- | --- | --- |
| bytescan | 21.0 ms | 5.7 ms | 8.4 ms |

That is 3.7x faster than the scalar build and 1.46x faster than clang on this kernel. The margin is real but narrow in
what it proves: this kernel's inner loop is exactly the shape the matcher recognises, and clang carries a general vector
loop with its own runtime checks. A length that is not a whole number of sixteen still runs the scalar loop, so the gain
applies only where the trip count is a literal multiple of sixteen.

### 0.68: the f64 kernels after the f64x2 paths

Two f64 shapes now compile to f64x2: element-wise `b[i] = a[i] * K1 + K2`, and the three-point stencil
`b[i] = a[i-1] + a[i] * K + a[i+1]`. Both keep a scalar tail, so any literal trip count works rather than only a
multiple of two or sixteen. Same kernels, same answers, five interleaved precompiled rounds, medians:

| kernel | dwasm 0.66 | dwasm 0.67 | dwasm 0.68 | clang -O2 |
| --- | --- | --- | --- | --- |
| bytescan | 21.0 ms | 5.6 ms | 5.6 ms | 8.4 ms |
| stencil | 26.9 ms | 26.9 ms | 19.5 ms | 17.9 ms |

The stencil is 1.38x faster than the 0.66 build and 1.09x behind clang. The three loads are unaligned (`align=1` in the
memarg) and overlap at -8, 0 and +8 bytes from the source pointer, and the arithmetic runs in the order the scalar
expression ran in, so every lane is bit-identical to the scalar result. The gate checks the printed answer against the
Python reference build and requires the two modules to be byte identical; the bench output matches clang's to the digit.

What this does not cover: a constant that is written with a unary minus, such as `a[i] * -1.5`, still takes the scalar
path, because the literal reaches the matcher as a negation node rather than a float literal. The element-wise gate
records that case as `vector=0` rather than hiding it.

