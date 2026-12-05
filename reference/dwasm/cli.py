"""Command line entry point for the D working language."""

import argparse
import os
import subprocess
import sys

from .check import CheckError, check
from .codegen import compile_program
from .interp import Trap, run
from .parser import ParseError, parse


def build(source_path, output_path=None):
    with open(source_path, "r", encoding="utf-8") as handle:
        source = handle.read()
    program = check(parse(source))
    module = compile_program(program)
    if output_path:
        with open(output_path, "wb") as handle:
            handle.write(module)
    return module


def main(argv=None):
    parser = argparse.ArgumentParser(prog="dwasm", description="compile and run the D working language")
    sub = parser.add_subparsers(dest="command", required=True)

    build_cmd = sub.add_parser("build", help="compile a source file to a WebAssembly module")
    build_cmd.add_argument("source")
    build_cmd.add_argument("-o", "--output", default=None)

    run_cmd = sub.add_parser("run", help="compile and run a source file under wasmtime")
    run_cmd.add_argument("source")
    run_cmd.add_argument("--wasmtime", default=os.environ.get("WASMTIME", "wasmtime"))

    interp_cmd = sub.add_parser("interpret", help="run a source file under the reference interpreter")
    interp_cmd.add_argument("source")

    check_cmd = sub.add_parser("check", help="parse and type check a source file")
    check_cmd.add_argument("source")

    args = parser.parse_args(argv)

    if args.command == "interpret":
        with open(args.source, "r", encoding="utf-8") as handle:
            program = check(parse(handle.read()))
        try:
            sys.stdout.write(run(program))
        except Trap as exc:
            sys.stdout.write("trap: %s\n" % exc)
            return 1
        return 0

    if args.command == "check":
        try:
            with open(args.source, "r", encoding="utf-8") as handle:
                check(parse(handle.read()))
        except (ParseError, CheckError) as exc:
            sys.stderr.write("%s: %s\n" % (args.source, exc))
            return 1
        print("%s: ok" % args.source)
        return 0

    if args.command == "build":
        module = build(args.source, args.output)
        if args.output:
            print("%s: %d bytes" % (args.output, len(module)))
        return 0

    if args.command == "run":
        module = build(args.source)
        path = os.path.join("/tmp", "dwasm-run.wasm")
        with open(path, "wb") as handle:
            handle.write(module)
        return subprocess.call([args.wasmtime, "run", path])

    return 2
