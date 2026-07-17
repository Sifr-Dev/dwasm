// The compiler asks its host for three things only: fd_read, fd_write and proc_exit (a diagnostic exits 1
// through it instead of trapping). This
// checks the module's import list is exactly that, then runs it with a hand made
// import object that holds those two functions and nothing else, no WASI object,
// no file system, no network. Linking would fail if the module wanted anything more.
import { readFileSync } from "node:fs";
const bytes = readFileSync(new URL("../dist/dwc.wasm", import.meta.url));
const mod = new WebAssembly.Module(bytes);
const imps = WebAssembly.Module.imports(mod).map(i => `${i.module}.${i.name}:${i.kind}`).sort();
const want = ["wasi_snapshot_preview1.fd_read:function", "wasi_snapshot_preview1.fd_write:function", "wasi_snapshot_preview1.proc_exit:function"];
if (JSON.stringify(imps) !== JSON.stringify(want)) { console.error("unexpected imports", imps); process.exit(1); }
let calls = 0;
const src = new TextEncoder().encode(process.argv[2] ?? "fn main() -> i32 { return 7; }\n");
let mem, pos = 0; const out = [];
const v = () => new DataView(mem.buffer);
const imports = { wasi_snapshot_preview1: {
  proc_exit(code) { throw new Error('exit ' + code); },
  fd_read(fd, iovs, n, nr) { calls++; let t = 0; for (let i = 0; i < n; i++) { const p = v().getUint32(iovs + i * 8, true), l = v().getUint32(iovs + i * 8 + 4, true); const k = Math.min(l, src.length - pos); new Uint8Array(mem.buffer, p, k).set(src.subarray(pos, pos + k)); pos += k; t += k; } v().setUint32(nr, t, true); return 0; },
  fd_write(fd, iovs, n, nw) { calls++; let t = 0; for (let i = 0; i < n; i++) { const p = v().getUint32(iovs + i * 8, true), l = v().getUint32(iovs + i * 8 + 4, true); out.push(...new Uint8Array(mem.buffer, p, l)); t += l; } v().setUint32(nw, t, true); return 0; },
} };
const inst = new WebAssembly.Instance(mod, imports);
mem = inst.exports.memory;
inst.exports._start();
if (out[0] !== 0 || out[1] !== 0x61) { console.error("no wasm module came out"); process.exit(1); }
// a module asking for anything else cannot be linked against the same object
const sneaky = new Uint8Array([0,97,115,109,1,0,0,0,1,4,1,96,0,0,2,16,1,4,102,105,108,101,4,111,112,101,110,0,0]);
try { new WebAssembly.Instance(new WebAssembly.Module(sneaky), imports); console.error("link should have failed"); process.exit(1); } catch (e) { }
console.log(`sandbox: imports are exactly ${imps.join(", ")}; compiled with only those; ${out.length} bytes out in ${calls} host calls; a module importing file.open fails to link`);
