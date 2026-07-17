#!/usr/bin/env python3
"""Browser check: loads web/dwc.wasm and web/wv.wasm in headless Chrome, compiles every conformance accept program and
example in the page, validates each module with wv.wasm, and compares the sha256 of the module with the one the Python
reference compiler gives. Then runs each program that imports from env in the page and compares its output with
the .out file. Needs google-chrome on PATH. Prints one summary line; exit 1 on any difference."""
import glob, hashlib, http.server, json, os, shutil, subprocess, sys, tempfile, threading, urllib.parse
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
tmp = tempfile.mkdtemp()
for f in ("dwasm.js", "dwc.wasm", "wv.wasm"): shutil.copy(os.path.join(root, "web", f), tmp)
os.mkdir(tmp + "/p")
names = []
for f in sorted(glob.glob(root + "/conformance/accept/*.dw")) + sorted(glob.glob(root + "/examples/*.dw")):
    n = os.path.basename(os.path.dirname(f)) + "_" + os.path.basename(f); shutil.copy(f, tmp + "/p/" + n); names.append(n)
json.dump(names, open(tmp + "/list.json", "w"))
open(tmp + "/t.html", "w").write("""<script type="module">
import {loadCompiler} from "./dwasm.js";
const c = await loadCompiler("dwc.wasm"), wv = await loadCompiler("wv.wasm");
const hex = async u => [...new Uint8Array(await crypto.subtle.digest("SHA-256", u))].map(b => b.toString(16).padStart(2, "0")).join("");
const names = await (await fetch("list.json")).json();
const res = {};
for (const n of names) {
  const s = await (await fetch("p/" + n)).text(); const r = c.compile(s);
  if (!r.ok) { res[n] = ["E"]; continue; }
  const v = wv.compile(r.wasm);
  let out = null;
  if (v.ok && s.includes("import fn")) { const run = await c.run(r.wasm); out = run.stdout + (run.trap ? "[trap]" : ""); }
  res[n] = [await hex(r.wasm), v.ok, out];
}
await fetch("/done?" + encodeURIComponent(JSON.stringify(res)));
</script>""")
got = {}
class H(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **k): super().__init__(*a, directory=tmp, **k)
    def do_GET(self):
        if self.path.startswith("/done"): got["r"] = json.loads(urllib.parse.unquote(self.path[6:])); self.send_response(200); self.end_headers(); return
        super().do_GET()
    def log_message(self, *a): pass
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
ver = subprocess.run(["google-chrome", "--version"], capture_output=True, text=True).stdout.strip()
for attempt in range(4):   # headless Chrome sometimes exits before the page's last request lands; run again
    subprocess.run(["google-chrome", "--headless=new", "--no-sandbox", "--disable-gpu", "--virtual-time-budget=60000", "--dump-dom", "http://127.0.0.1:%d/t.html" % srv.server_address[1]], capture_output=True, timeout=100)
    if got.get("r"): break
res = got.get("r")
if not res: sys.exit("no result from the page")
bad = nimp = 0
for n, v in res.items():
    src = open(tmp + "/p/" + n, "rb").read()
    p = subprocess.run([sys.executable, os.path.join(root, "tools/pydwc.py")], input=src, capture_output=True)
    ref = ["E"] if p.returncode else [hashlib.sha256(p.stdout).hexdigest()]
    if v[0] != ref[0] or (v[0] != "E" and not v[1]):
        bad += 1; print("DIFF", n)
    if len(v) > 2 and v[2] is not None:
        nimp += 1
        base = os.path.join(root, "conformance/accept", n.split("_", 1)[1][:-3])
        if os.path.exists(base + ".out") and not os.path.exists(base + ".in"):
            want = open(base + ".out").read() + ("[trap]" if os.path.exists(base + ".trap") else "")
            if v[2] != want: bad += 1; print("OUTPUT DIFF", n, repr(v[2][:50]), repr(want[:50]))
print("chrome: %s; %d programs compiled and validated in the page, same sha256 as the Python reference; %d import programs also run in the page; %d differences" % (ver, len(res), nimp, bad))
sys.exit(1 if bad else 0)
