#!/usr/bin/env python3
"""What other tools do with deeply nested input, each in its own syntax.

usage: deep_others.py WABT_JS_DIR BINARYEN_DIR ASC_DIR [MOONC_DIR]
The input is one expression nested N levels, N = 100, 10000, 100000: folded
(i32.add (i32.const 1) ...) for the WebAssembly text tools, (1 + (1 + ... 1)) for
AssemblyScript and MoonBit. Every tool runs with its defaults (no raised stack
sizes), with a 120 second timeout. The outcome is printed as the tool reports it.
Only what is measured is printed; a missing tool is skipped."""
import os, shutil, subprocess, sys, tempfile
W, B, A = [os.path.abspath(a) for a in sys.argv[1:4]]
M = os.path.abspath(sys.argv[4]) if len(sys.argv) > 4 else None
tmp = tempfile.mkdtemp()
def run(cmd, **kw):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=120, **kw)
        return p.returncode, (p.stdout + p.stderr).strip().replace("\n", " ")[:90]
    except subprocess.TimeoutExpired:
        return "timeout", ""
open(os.path.join(tmp, "wabt.js"), "w").write(
 "const f=require(%r);f().then(W=>{try{const m=W.parseWat('x.wat',require('fs').readFileSync(process.argv[2],'utf8'));m.validate();console.log('OK',m.toBinary({}).buffer.length)}catch(e){console.log('ERR',String(e.message||e).slice(0,80))}})" % W)
open(os.path.join(tmp, "bin.mjs"), "w").write(
 "import B from %r;import fs from 'fs';try{const m=B.parseText(fs.readFileSync(process.argv[2],'utf8'));console.log('OK',m.validate(),m.emitBinary().length)}catch(e){console.log('ERR',String(e.message||e).slice(0,80))}" % os.path.join(B, "index.js"))
for n in (100, 10000, 100000):
    wat = os.path.join(tmp, "d%d.wat" % n); ts = os.path.join(tmp, "d%d.ts" % n); mb = os.path.join(tmp, "d%d.mbt" % n)
    open(wat, "w").write('(module (func (export "f") (result i32) ' + '(i32.add (i32.const 1) ' * n + '(i32.const 1)' + ')' * n + '))')
    open(ts, "w").write('export function f(): i32 { return ' + '(1 + ' * n + '1' + ')' * n + '; }\n')
    open(mb, "w").write('pub fn f() -> Int {\n  ' + '(1 + ' * n + '1' + ')' * n + '\n}\n')
    print("== %d levels" % n)
    if shutil.which("wat2wasm"): print("wat2wasm", *run(["wat2wasm", wat, "-o", os.path.join(tmp, "o.wasm")]))
    if shutil.which("wasm-tools"): print("wasm-tools parse", *run(["wasm-tools", "parse", wat, "-o", os.path.join(tmp, "o.wasm")]))
    print("wabt.js", *run(["node", os.path.join(tmp, "wabt.js"), wat]))
    print("binaryen.js", *run(["node", os.path.join(tmp, "bin.mjs"), wat]))
    print("asc -O0", *run(["node", os.path.join(A, "bin", "asc.js"), ts, "-o", os.path.join(tmp, "o.wasm"), "-O0", "--runtime", "stub"]))
    if M: print("moonc check", *run(["node", os.path.join(M, "moonc.js"), "check", "-std-path", M, mb, "-o", os.path.join(tmp, "o%d.mi" % n)]))
