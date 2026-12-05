#!/usr/bin/env python3
"""The Python compiler as a filter: D source on stdin, module on stdout, exit 1 and the
error on stdout when the program is rejected. The same contract as dist/dwc.wasm,
including the diagnostic: the message, then the source line and a caret under the column."""
import os, sys, threading
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "reference"))
sys.setrecursionlimit(1000000)
threading.stack_size(512 * 1024 * 1024)
rc = [0]


def diagnostic(source, error):
    """The message line, then the source line and a caret under the column, the way the
    compiler in D prints them (01_util.dw fail2): only when the line is at most 200 bytes
    and the position is inside it."""
    lines = source.split("\n")
    text = str(error)
    if not getattr(error, "excerpt", True):
        return text + "\n\n^"
    if error.line - 1 >= len(lines):
        return text
    line = lines[error.line - 1]
    if line.endswith("\r"):
        line = line[:-1]
    if len(line) > 200 or error.col - 1 > len(line):
        return text
    caret = "".join("\t" if ch == "\t" else " " for ch in line[:error.col - 1]) + "^"
    return text + "\n" + line + "\n" + caret


def work():
    from dwasm.parser import parse, ParseError
    from dwasm.check import check, CheckError
    from dwasm.codegen import compile_program
    source = sys.stdin.buffer.read().decode("latin-1")
    try:
        out = compile_program(check(parse(source)))
    except (ParseError, CheckError) as e:
        sys.stdout.write(diagnostic(source, e) + "\n"); rc[0] = 1; return
    except RecursionError:
        sys.stderr.write("internal error: the reference compiler ran out of stack\n"); rc[0] = 2; return
    except Exception as e:
        sys.stderr.write("internal error: %r\n" % (e,)); rc[0] = 2; return
    sys.stdout.buffer.write(out)


t = threading.Thread(target=work); t.start(); t.join()
sys.exit(rc[0])
