// exports.dw is compiled by dist/dwc.wasm, then the module's export list is read back
// and the exported functions are called from Node with only the WASI imports the
// module declares. Also checks that each export is a function with the source name.
import { readFileSync, writeFileSync } from "node:fs";
import { execFileSync } from "node:child_process";
const root = new URL("..", import.meta.url).pathname;
const bytes = execFileSync("wasmtime", ["run", root + "dist/dwc.wasm"], { input: readFileSync(root + "examples/exports.dw") });
const mod = new WebAssembly.Module(bytes);
const ex = WebAssembly.Module.exports(mod).map(e => `${e.name}:${e.kind}`);
const want = ["_start:function", "memory:memory", "square:function", "hypot2:function"];
if (JSON.stringify(ex) !== JSON.stringify(want)) { console.error("exports", ex); process.exit(1); }
const out = [];
let mem;
const inst = new WebAssembly.Instance(mod, { wasi_snapshot_preview1: { proc_exit(code) { throw new Error('exit ' + code); }, fd_write(fd, iovs, n, nw) { const dv = new DataView(mem.buffer); let t = 0; for (let i = 0; i < n; i++) { const p = dv.getUint32(iovs + i * 8, true), l = dv.getUint32(iovs + i * 8 + 4, true); out.push(...new Uint8Array(mem.buffer, p, l)); t += l; } dv.setUint32(nw, t, true); return 0; } } });
mem = inst.exports.memory;
const a = inst.exports.square(9), b = inst.exports.hypot2(3n, 4n);
if (a !== 81 || b !== 25n) { console.error("wrong results", a, b); process.exit(1); }
if (out.length !== 0) { console.error("calling an export ran main"); process.exit(1); }
console.log(`exports: ${ex.join(", ")}; square(9) = ${a}, hypot2(3, 4) = ${b}; no output from calling them`);
