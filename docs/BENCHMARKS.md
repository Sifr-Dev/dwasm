# Benchmarks

Methodology, versions and raw data for every timing claim. Clean reruns: `bench/raw/clean41.json` and `clean61.json` (fresh copy, 41 and 61 rounds, dwasm 14.38 and 14.70 ms, run 1 14.91 ms).

## Method
- One input: `bench/large.dw`, 301 functions, 250,064 bytes (made by `bench/gen.py`). The same program as WebAssembly text (821,672 bytes) for wat2wasm and wasm-tools, and as AssemblyScript (235,118 bytes) for asc.
- Track A (like for like): the same D source through dwasm builds. Track B (context): other tools on equivalent inputs. Track B says what a tool costs for a job of this size, not who parses D faster.
- Every round runs each contender once, starting at a rotating position, so machine drift lands on all alike. Each contender also runs a one line program; startup is that median, marginal is total minus startup. asc runs every 4th round only.
- Every output is checked with `wasm-tools validate`; dwasm output is compared byte for byte with the Python reference.
- Compare rows only within one table. Ties within about 3 percent are ties.
- Machine: 1 CPU, shared, noisy. The run below was about 3 times slower than earlier runs of the same code (dwasm 14.9 ms here, 5.4 ms earlier), so absolute figures differ from the README's older tables.

## Reproduce
```
make bootstrap
python3 bench/run_bench.py 61 bench/raw/mine.json
python3 bench/report.py bench/raw/mine.json
python3 bench/check_numbers.py bench/raw/mine.json docs/BENCHMARKS.md
```
Raw samples, CPU model, load average, git commit and dwc sha256 are in the JSON (`bench/raw/run1.json`).

## Versions
wasmtime 27.0.0, Node v22.23.5, wasm-tools 1.219.1, wabt wat2wasm 1.0.36, AssemblyScript 0.28.21, Python 3.10.12.

## Run 1 (31 rounds, `bench/raw/run1.json`)
| contender | track | total ms | startup ms | marginal ms | p25 total | samples | output bytes |
|---|---|---|---|---|---|---|---|
| dwasm current, wasmtime | A | 14.91 | 6.70 | 8.21 | 14.31 | 31 | 84409 |
| dwasm current, wasmtime precompiled | A | 12.18 | 4.75 | 7.43 | 11.70 | 31 | 84409 |
| dwasm current, node | A | 65.24 | 47.66 | 17.59 | 63.36 | 31 | 84409 |
| dwasm 0.8.0 (first work stack build), wasmtime | A | 15.91 | 6.24 | 9.67 | 15.57 | 31 | 84409 |
| dwasm 0.6.0 (nesting limited by the host stack), wasmtime | A | 13.26 | 5.79 | 7.47 | 12.81 | 31 | 84409 |
| dwasm 0.4.0 (Rust build), wasmtime | A | 14.95 | 7.92 | 7.02 | 14.51 | 31 | 84409 |
| dwasm 0.4.0 (Rust build), wasmtime precompiled | A | 11.43 | 4.79 | 6.64 | 11.28 | 31 | 84409 |
| wat2wasm (wabt) | B | 23.09 | 1.95 | 21.15 | 22.86 | 31 | 83866 |
| wasm-tools parse | B | 18.26 | 2.39 | 15.87 | 18.00 | 31 | 91341 |
| AssemblyScript asc -O0 | B | 1823.58 | 1391.49 | 432.09 | 1798.22 | 8 | 84170 |
| AssemblyScript asc -O1 | B | 3237.40 | 1425.64 | 1811.76 | 3204.54 | 8 | 59835 |

## Interleaved A/B, 25 rounds (`bench/raw/ab-1.txt`)
```
cur wasm                     total  14.67  startup  6.59  marginal  8.08   (p25 total  14.54, p25 startup  6.26)
cur aot                      total  12.25  startup  4.88  marginal  7.36   (p25 total  11.91, p25 startup  4.80)
v013 wasm                    total  14.73  startup  6.67  marginal  8.06   (p25 total  14.41, p25 startup  6.38)
v013 aot                     total  12.35  startup  5.08  marginal  7.27   (p25 total  11.87, p25 startup  4.83)
v06 wasm                     total  13.42  startup  6.00  marginal  7.42   (p25 total  12.92, p25 startup  5.76)
v06 aot                      total  12.25  startup  4.95  marginal  7.30   (p25 total  12.00, p25 startup  4.71)
```
## Result and what contradicts the earlier README
- Against 0.6.0 the current build is about 9 percent slower end to end as a plain module (14.67 against 13.42 ms), and the whole gap is startup (6.59 against 6.00 ms, the runtime compiling a bigger module: 25,955 bytes now). Precompiled they tie (12.25 and 12.25 ms). The older README called plain 0.9 against 0.6.0 a tie; with a bigger module and on this slower machine the plain-module gap shows. I report it as a startup cost, not a compile speed change: current and 0.13.0 are within 1 percent of each other.
- The Rust 0.4.0 build ties the current build end to end in run 1 (14.95 against 14.91 ms) and is faster on the marginal work (7.02 against 8.21 ms).
- 25 and 31 rounds are fewer than the 41 I use for claims. Treat these as indications.

- Against wasm-tools parse the current build is 1.26 times quicker in the 61 round clean run (18.51 against 14.70 ms), not the 1.6 the older README states for a quieter machine.
