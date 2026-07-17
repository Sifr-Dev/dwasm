// Runs a compiler module built from compiler/dwc.dw under Node's WASI.
// The source goes in on standard input and the module comes out on standard
// output, the same contract wasmtime uses.
//
//   node host/run_stdio.mjs <dwc.wasm> < program.dw > program.wasm

import { readFile } from "node:fs/promises";
import { readSync, writeSync } from "node:fs";
import { WASI } from "node:wasi";
import { argv, exit } from "node:process";

const compilerPath = argv[2];
if (!compilerPath) {
  console.error("usage: node host/run_stdio.mjs <dwc.wasm> < source.dw > out.wasm");
  exit(2);
}
const wasi = new WASI({ version: "preview1", args: [compilerPath], env: {}, stdin: 0, stdout: 1, stderr: 2 });
const bytes = await readFile(compilerPath);
const imports = wasi.getImportObject();
// The compiler writes its output in 64 KB chunks and does not look at how many
// bytes the host took. Node's own fd_write can take less than a full chunk when
// stdout is a pipe, so this one writes every byte, retrying when the pipe is full.
const wasiImport = imports.wasi_snapshot_preview1;
const nodeFdWrite = wasiImport.fd_write;
const nodeFdRead = wasiImport.fd_read;
let memory = null;
// Reading stdin from a pipe can report "try again" or return a short count. The
// compiler stops reading at the first empty read, so wait here until there is
// data or the end of the input.
wasiImport.fd_read = (fd, iovs, count, nread) => {
  if (fd !== 0) return nodeFdRead(fd, iovs, count, nread);
  const view = new DataView(memory.buffer);
  let total = 0;
  for (let i = 0; i < count; i++) {
    const ptr = view.getUint32(iovs + i * 8, true);
    const len = view.getUint32(iovs + i * 8 + 4, true);
    const chunk = new Uint8Array(memory.buffer, ptr, len);
    let off = 0;
    while (off < len) {
      let got;
      try {
        got = readSync(0, chunk, off, len - off);
      } catch (error) {
        if (error.code === "EAGAIN") continue;
        if (error.code === "EOF") got = 0;
        else return 29;
      }
      if (got === 0) break;
      off += got;
    }
    total += off;
    if (off < len) break;
  }
  view.setUint32(nread, total, true);
  return 0;
};
wasiImport.fd_write = (fd, iovs, count, nwritten) => {
  if (fd !== 1 && fd !== 2) return nodeFdWrite(fd, iovs, count, nwritten);
  const view = new DataView(memory.buffer);
  let total = 0;
  for (let i = 0; i < count; i++) {
    const ptr = view.getUint32(iovs + i * 8, true);
    const len = view.getUint32(iovs + i * 8 + 4, true);
    const chunk = new Uint8Array(memory.buffer, ptr, len);
    let off = 0;
    while (off < len) {
      try {
        off += writeSync(fd, chunk, off, len - off);
      } catch (error) {
        if (error.code !== "EAGAIN") return 29;
      }
    }
    total += len;
  }
  view.setUint32(nwritten, total, true);
  return 0;
};
const { instance } = await WebAssembly.instantiate(bytes, imports);
memory = instance.exports.memory;
try {
  exit(wasi.start(instance));
} catch (error) {
  exit(1);
}
