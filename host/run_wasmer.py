#!/usr/bin/env python3
"""Runs a module that needs only fd_read and fd_write on the wasmer engine (pip install wasmer
wasmer_compiler_cranelift), stdin to stdout. Usage: run_wasmer.py module.wasm < in > out"""
import struct, sys
from wasmer import engine, Store, Module, Instance, ImportObject, Function, FunctionType, Type
from wasmer_compiler_cranelift import Compiler
store = Store(engine.JIT(Compiler))
module = Module(store, open(sys.argv[1], "rb").read())
data = sys.stdin.buffer.read(); pos = [0]; out = sys.stdout.buffer; mem = [None]
def fd_read(fd, iovs, n, nr):
    b = mem[0].uint8_view(); t = 0
    for i in range(n):
        p, l = struct.unpack("<II", bytes(b[iovs + i * 8: iovs + i * 8 + 8]))
        k = min(l, len(data) - pos[0]); b[p:p + k] = list(data[pos[0]:pos[0] + k]); pos[0] += k; t += k
    mem[0].uint8_view()[nr:nr + 4] = list(struct.pack("<I", t)); return 0
def fd_write(fd, iovs, n, nw):
    b = mem[0].uint8_view(); t = 0
    for i in range(n):
        p, l = struct.unpack("<II", bytes(b[iovs + i * 8: iovs + i * 8 + 8]))
        out.write(bytes(b[p:p + l])); t += l
    mem[0].uint8_view()[nw:nw + 4] = list(struct.pack("<I", t)); return 0
ft = FunctionType([Type.I32] * 4, [Type.I32])
io = ImportObject(); io.register("wasi_snapshot_preview1", {"fd_read": Function(store, fd_read, ft), "fd_write": Function(store, fd_write, ft)})
inst = Instance(module, io); mem[0] = inst.exports.memory
try: inst.exports._start()
except Exception: sys.exit(1)
out.flush()
