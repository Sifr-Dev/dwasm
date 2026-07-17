#!/usr/bin/env python3
"""Generates the benchmark inputs.

Three files are written: a D program, a WebAssembly text file with the same
number of functions and a comparable number of instructions, and an
AssemblyScript program that performs the same arithmetic. Each front end parses
its own language, so the numbers are a comparison of the same job rather than of
the same input; that caveat is repeated in the report.

The AssemblyScript program reads its starting value through an import so that
the compiler cannot fold the whole program into one constant.
"""

import os

HERE = os.path.dirname(os.path.abspath(__file__))
FUNCTIONS = 300
BODY_STATEMENTS = 12


def gen_d(path):
    lines = []
    for f in range(FUNCTIONS):
        lines.append("fn work%d(seed: i32) -> i32 {" % f)
        lines.append("    let total: i32 = seed;")
        for s in range(BODY_STATEMENTS):
            lines.append("    total = total * 3 + %d;" % (s + f))
            lines.append("    total = total - total / 7;")
        lines.append("    return total;")
        lines.append("}")
        lines.append("")
    lines.append("fn main() -> i32 {")
    lines.append("    let acc: i32 = 0;")
    for f in range(FUNCTIONS):
        lines.append("    acc = acc + work%d(acc %% %d + 1);" % (f, 97))
    lines.append("    print(acc);")
    lines.append("    return 0;")
    lines.append("}")
    lines.append("")
    text = "\n".join(lines)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return len(text)


def gen_as(path):
    lines = ['@external("env", "seed") declare function seed(): i32;', '']
    for f in range(FUNCTIONS):
        lines.append("function work%d(seed: i32): i32 {" % f)
        lines.append("  let total: i32 = seed;")
        for s in range(BODY_STATEMENTS):
            lines.append("  total = total * 3 + %d;" % (s + f))
            lines.append("  total = total - total / 7;")
        lines.append("  return total;")
        lines.append("}")
        lines.append("")
    lines.append("export function main(): i32 {")
    lines.append("  let acc: i32 = seed();")
    for f in range(FUNCTIONS):
        lines.append("  acc = acc + work%d(acc %% 97 + 1);" % f)
    lines.append("  return acc;")
    lines.append("}")
    lines.append("")
    text = "\n".join(lines)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return len(text)


def gen_wat(path):
    lines = ['(module', '  (import "wasi_snapshot_preview1" "fd_write" (func $fd (param i32 i32 i32 i32) (result i32)))']
    for f in range(FUNCTIONS):
        lines.append("  (func $work%d (param $seed i32) (result i32)" % f)
        lines.append("    (local $total i32)")
        lines.append("    local.get $seed")
        lines.append("    local.set $total")
        for s in range(BODY_STATEMENTS):
            lines.append("    local.get $total")
            lines.append("    i32.const 3")
            lines.append("    i32.mul")
            lines.append("    i32.const %d" % (s + f))
            lines.append("    i32.add")
            lines.append("    local.set $total")
            lines.append("    local.get $total")
            lines.append("    local.get $total")
            lines.append("    i32.const 7")
            lines.append("    i32.div_s")
            lines.append("    i32.sub")
            lines.append("    local.set $total")
        lines.append("    local.get $total")
        lines.append("  )")
    lines.append("  (func $_start")
    lines.append("    (local $acc i32)")
    for f in range(FUNCTIONS):
        lines.append("    local.get $acc")
        lines.append("    local.get $acc")
        lines.append("    i32.const 97")
        lines.append("    i32.rem_s")
        lines.append("    i32.const 1")
        lines.append("    i32.add")
        lines.append("    call $work%d" % f)
        lines.append("    i32.add")
        lines.append("    local.set $acc")
    lines.append("  )")
    lines.append('  (export "_start" (func $_start))')
    lines.append(")")
    lines.append("")
    text = "\n".join(lines)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return len(text)


if __name__ == "__main__":
    d = gen_d(os.path.join(HERE, "large.dw"))
    w = gen_wat(os.path.join(HERE, "large.wat"))
    as_dir = os.path.join(HERE, "as")
    os.makedirs(as_dir, exist_ok=True)
    a = gen_as(os.path.join(as_dir, "large.ts"))
    print("large.dw %d bytes, large.wat %d bytes, as/large.ts %d bytes" % (d, w, a))
