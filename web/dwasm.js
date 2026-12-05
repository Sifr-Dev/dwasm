// Compile and run D programs in the browser with dwc.wasm. No dependencies.
// The compiler needs two host calls, fd_read for the source and fd_write for the
// module (or the error text), so the whole WASI layer is this file.

function wasiHost(input) {
  let mem = null, pos = 0;
  const out = [];
  const err = [];
  const imports = {
    wasi_snapshot_preview1: {
      fd_read(fd, iovs, count, nread) {
        const v = new DataView(mem.buffer);
        let total = 0;
        for (let i = 0; i < count; i++) {
          const ptr = v.getUint32(iovs + i * 8, true), len = v.getUint32(iovs + i * 8 + 4, true);
          const n = Math.min(len, input.length - pos);
          new Uint8Array(mem.buffer, ptr, n).set(input.subarray(pos, pos + n));
          pos += n; total += n;
          if (n < len) break;
        }
        v.setUint32(nread, total, true);
        return 0;
      },
      fd_write(fd, iovs, count, nwritten) {
        const v = new DataView(mem.buffer);
        let total = 0;
        for (let i = 0; i < count; i++) {
          const ptr = v.getUint32(iovs + i * 8, true), len = v.getUint32(iovs + i * 8 + 4, true);
          (fd === 2 ? err : out).push(new Uint8Array(mem.buffer.slice(ptr, ptr + len)));
          total += len;
        }
        v.setUint32(nwritten, total, true);
        return 0;
      },
      proc_exit(code) { throw new Error("exit " + code); },
    },
  };
  return { imports, bind(memory) { mem = memory; }, out, err };
}

function join(chunks) {
  const n = chunks.reduce((a, c) => a + c.length, 0), r = new Uint8Array(n);
  let o = 0;
  for (const c of chunks) { r.set(c, o); o += c.length; }
  return r;
}

// The host for `import fn` in this page: the same six functions as host/env.wat (a counter and a few pure ones).
// A program that imports anything else cannot be instantiated here, and the page shows the error.
export function envHost() {
  let n = 0;
  return {
    inc: (x) => (x + 1) | 0,
    mul64: (a, b) => BigInt.asIntN(64, a * b),
    half: (x) => x * 0.5,
    mix: (a, b, c) => a + Number(b) + c,
    tick: () => (n = (n + 1) | 0),
    bump: (x) => { n = (n + x) | 0; },
  };
}

export async function loadCompiler(url) {
  const module = await WebAssembly.compileStreaming(fetch(url));
  const dec = new TextDecoder();
  return {
    // returns { ok, wasm } or { ok: false, message } where message is "line:col: text" plus the excerpt
    compile(source) {
      const host = wasiHost(typeof source === "string" ? new TextEncoder().encode(source) : source);
      const instance = new WebAssembly.Instance(module, host.imports);
      host.bind(instance.exports.memory);
      let trapped = false;
      try { instance.exports._start(); } catch (e) { trapped = true; }
      const bytes = join(host.out);
      if (trapped) return { ok: false, message: dec.decode(bytes) };
      return { ok: true, wasm: bytes };
    },
    // runs a compiled program, returns what it printed
    async run(wasm) {
      const host = wasiHost(new Uint8Array(0));
      host.imports.env = envHost();
      const { instance } = await WebAssembly.instantiate(wasm, host.imports);
      host.bind(instance.exports.memory);
      let trap = null;
      try { instance.exports._start(); } catch (e) { trap = String(e.message || e); }
      return { stdout: dec.decode(join(host.out)), trap };
    },
  };
}
