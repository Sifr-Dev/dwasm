// Hostile input against the compiler, run with an import object that holds only fd_read, fd_write and
// proc_exit. Records every host call. A module that asked for anything else would fail to link.
// For each input: how the compiler ended, host calls, wall time, and for the output module
// its import list and wasm-tools validation. Nothing here shows the compiler is bug free:
// it shows that on these inputs it could reach nothing but the two streams it was handed.
import { readFileSync, writeFileSync } from "node:fs";
import { spawnSync } from "node:child_process";
const mod = new WebAssembly.Module(readFileSync(new URL("../dist/dwc.wasm", import.meta.url)));
const want = ["wasi_snapshot_preview1.fd_read", "wasi_snapshot_preview1.fd_write", "wasi_snapshot_preview1.proc_exit"];
const got = WebAssembly.Module.imports(mod).map(i => `${i.module}.${i.name}`).sort();
if (JSON.stringify(got) !== JSON.stringify(want)) { console.error("unexpected imports", got); process.exit(1); }
function compile(src) {
  let mem, pos = 0, calls = { fd_read: 0, fd_write: 0 }; const out = [];
  const v = () => new DataView(mem.buffer);
  const io = { wasi_snapshot_preview1: {
    proc_exit(code) { calls.proc_exit = (calls.proc_exit || 0) + 1; throw new Error('exit ' + code); },
    fd_read(fd, iovs, n, nr) { calls.fd_read++; if (fd !== 0) return 8; let t = 0; for (let i = 0; i < n; i++) { const p = v().getUint32(iovs + i * 8, true), l = v().getUint32(iovs + i * 8 + 4, true); const k = Math.min(l, src.length - pos); new Uint8Array(mem.buffer, p, k).set(src.subarray(pos, pos + k)); pos += k; t += k; } v().setUint32(nr, t, true); return 0; },
    fd_write(fd, iovs, n, nw) { calls.fd_write++; if (fd !== 1) return 8; let t = 0; for (let i = 0; i < n; i++) { const p = v().getUint32(iovs + i * 8, true), l = v().getUint32(iovs + i * 8 + 4, true); out.push(Buffer.from(mem.buffer, p, l).subarray()); t += l; } v().setUint32(nw, t, true); return 0; },
  } };
  const inst = new WebAssembly.Instance(mod, io); mem = inst.exports.memory;
  let end = "returned"; const t0 = performance.now();
  try { inst.exports._start(); } catch (e) { end = "trap: " + String(e.message).slice(0, 40); }
  return { end, calls, ms: performance.now() - t0, out: Buffer.concat(out), pages: mem.buffer.byteLength / 65536 };
}
const T = new TextEncoder();
const rnd = n => { const b = new Uint8Array(n); let x = 12345; for (let i = 0; i < n; i++) { x = (x * 1103515245 + 12345) >>> 0; b[i] = x >>> 24; } return b; };
const cases = [
  ["file open attempt", T.encode('fn main() -> i32 { let f: i32 = open("/etc/passwd"); return f; }\n')],
  ["path in a string, read_in", T.encode('fn main() -> i32 { let p: i32 = "/etc/passwd"; return read_in(p, 100); }\n')],
  ["network import syntax", T.encode('import "net" fn connect(a: i32) -> i32;\nfn main() -> i32 { return connect(1); }\n')],
  ["2 MB of random bytes", rnd(2 << 20)],
  ["NUL bytes", new Uint8Array(100000)],
  ["1,000,000 open parens", T.encode("fn main() -> i32 { return " + "(".repeat(1e6) + "1" + ")".repeat(1e6) + "; }\n")],
  ["1,000,000 nested blocks", T.encode("fn main() -> i32 { " + "if 1 { ".repeat(1e6) + "return 1;" + " }".repeat(1e6) + " return 0; }\n")],
  ["infinite loop program", T.encode("fn main() -> i32 { while 1 { } return 0; }\n")],
  ["20,000 functions", T.encode(Array.from({ length: 20000 }, (_, i) => `fn f${i}() -> i32 { return ${i}; }\n`).join("") + "fn main() -> i32 { return f1(); }\n")],
  ["10 MB of one identifier", T.encode("fn " + "a".repeat(10 << 20) + "() {}")],
];
let bad = 0;
for (const [name, src] of cases) {
  const r = compile(src);
  let note = "error text (" + r.out.length + " bytes)";
  if (r.out.length > 4 && r.out[0] === 0 && r.out[1] === 0x61) {
    writeFileSync("/tmp/hostile.wasm", r.out);
    const m = new WebAssembly.Module(r.out);
    const imps = WebAssembly.Module.imports(m).map(i => i.module + "." + i.name).join(",") || "none";
    const val = spawnSync("wasm-tools", ["validate", "/tmp/hostile.wasm"]);
    const okv = val.status === 0;
    if (!okv) bad++;
    note = `wasm ${r.out.length} B, imports [${imps}], wasm-tools validate ${okv ? "ok" : "FAILED"}`;
    for (const i of WebAssembly.Module.imports(m)) if (!want.includes(i.module + "." + i.name)) bad++;
  }
  console.log(`${name.padEnd(26)} ${r.end.padEnd(9)} host calls r${r.calls.fd_read}/w${r.calls.fd_write}  ${r.ms.toFixed(1).padStart(7)} ms  mem ${r.pages} pages  ${note}`);
}
process.exit(bad ? 1 : 0);
