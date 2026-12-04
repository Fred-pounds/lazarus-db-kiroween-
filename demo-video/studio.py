"""A tiny local recording booth for the voice-over: a teleprompter for each line of script.json that records
your microphone in the browser and saves each take as demo-video/voice/<id>.webm.

    python3 demo-video/studio.py        # then open http://localhost:8020

Afterwards build the video with your voice:  demo-video/build.sh demo-video/voice"""
import html
import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
VOICE = HERE / "voice"
VOICE.mkdir(exist_ok=True)
PORT = 8020


def lines():
    out = []
    for l in json.loads((HERE / "script.json").read_text()):
        t = html.escape(l["text"])
        for w in sorted(l.get("emphasis", []), key=len, reverse=True):
            t = re.sub(r"(?<![\w>])" + re.escape(html.escape(w)) + r"(?![\w<])", "<b>" + html.escape(w) + "</b>", t,
                       count=1)
        out.append({"id": l["id"], "screen": l["on_screen"], "html": t,
                    "done": (VOICE / f"{l['id']}.webm").exists()})
    return out


PAGE = r"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Lazarus DB · voice booth</title>
<style>
 body{margin:0;background:#0b0a10;color:#e8e6f0;font-family:Inter,system-ui,sans-serif;display:flex;height:100vh}
 nav{width:230px;border-right:1px solid #2a2838;padding:14px;overflow:auto;flex:none}
 nav div{padding:7px 10px;border-radius:7px;cursor:pointer;font:14px monospace;color:#b8b4cc}
 nav div.on{background:#1d1b2a;color:#fff;box-shadow:inset 3px 0 0 #a78bfa}
 nav div.done::after{content:" ✓";color:#34d399}
 main{flex:1;padding:36px 56px;display:flex;flex-direction:column;gap:22px;overflow:auto}
 .id{font:15px monospace;color:#a78bfa}.scr{color:#8d8aa0;font-size:15px}
 .txt{font-size:34px;line-height:1.5;max-width:1000px}.txt b{color:#fbbf24}
 .bar{display:flex;gap:12px;align-items:center;flex-wrap:wrap}
 button{font-size:17px;padding:12px 20px;border-radius:10px;border:1px solid #3a3850;background:#16151f;color:#e8e6f0;cursor:pointer}
 button.rec{background:#7f1d1d;border-color:#ef4444}button.rec.live{background:#ef4444;animation:p 1s infinite}
 @keyframes p{50%{opacity:.6}}
 #st{color:#8d8aa0;font-size:15px}#meter{width:220px;height:10px;background:#1d1b2a;border-radius:5px;overflow:hidden}
 #lvl{height:100%;width:0;background:#34d399}
 .help{color:#6b6880;font-size:14px;margin-top:auto}
</style></head><body>
<nav id="nav"></nav>
<main>
 <div class="id" id="id"></div><div class="scr" id="scr"></div>
 <div class="txt" id="txt"></div>
 <div class="bar">
  <button class="rec" id="rec">● Record</button>
  <button id="play" disabled>▶ Play take</button>
  <button id="prev">← Prev</button><button id="next">Next →</button>
  <div id="meter"><div id="lvl"></div></div><span id="st"></span>
 </div>
 <audio id="au" controls style="width:420px;display:none"></audio>
 <div class="help">Space: start / stop recording · ← →: previous / next line · Each take is saved automatically
 when you stop (re-recording replaces it). Leave a beat of silence before and after; the build trims it.</div>
</main>
<script>
let L = __LINES__, i = Math.max(0, L.findIndex(l => !l.done)), mr = null, chunks = [], stream = null;
const $ = id => document.getElementById(id);
function draw() {
  $("nav").innerHTML = L.map((l, k) => `<div class="${k===i?'on':''} ${l.done?'done':''}" data-k="${k}">${k+1}. ${l.id}</div>`).join("");
  $("nav").querySelectorAll("div").forEach(d => d.onclick = () => { if (!mr) { i = +d.dataset.k; draw(); } });
  const l = L[i]; $("id").textContent = `${i+1} / ${L.length} · ${l.id}.webm`; $("scr").textContent = "On screen: " + l.screen;
  $("txt").innerHTML = l.html; $("play").disabled = !l.done; $("au").style.display = "none";
  $("st").textContent = l.done ? "recorded — press Record to redo" : "not recorded yet";
}
async function mic() {
  if (stream) return stream;
  stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: true, autoGainControl: true } });
  const ctx = new AudioContext(), an = ctx.createAnalyser(); ctx.createMediaStreamSource(stream).connect(an);
  const buf = new Uint8Array(an.fftSize);
  (function tick() { an.getByteTimeDomainData(buf); let m = 0; for (const v of buf) m = Math.max(m, Math.abs(v - 128));
    $("lvl").style.width = Math.min(100, m / 1.28) + "%"; $("lvl").style.background = m > 120 ? "#ef4444" : "#34d399"; requestAnimationFrame(tick); })();
  return stream;
}
async function toggle() {
  if (mr) { mr.stop(); return; }
  try { await mic(); } catch (e) { $("st").textContent = "Microphone blocked: " + e.message; return; }
  chunks = []; mr = new MediaRecorder(stream, { mimeType: "audio/webm" });
  mr.ondataavailable = e => chunks.push(e.data);
  mr.onstop = async () => {
    const blob = new Blob(chunks, { type: "audio/webm" }); mr = null; $("rec").classList.remove("live"); $("rec").textContent = "● Record";
    $("st").textContent = "saving…";
    const r = await fetch("/save/" + L[i].id, { method: "POST", body: blob });
    if (!r.ok) { $("st").textContent = "save failed: " + await r.text(); return; }
    L[i].done = true; draw(); $("au").src = URL.createObjectURL(blob); $("au").style.display = "block";
    $("st").textContent = "saved ✓ — listen back, redo, or press → for the next line";
  };
  mr.start(); $("rec").classList.add("live"); $("rec").textContent = "■ Stop"; $("st").textContent = "recording…";
}
$("rec").onclick = toggle;
$("play").onclick = () => { $("au").src = "/voice/" + L[i].id + ".webm?" + Date.now(); $("au").style.display = "block"; $("au").play(); };
$("prev").onclick = () => { if (!mr && i > 0) { i--; draw(); } };
$("next").onclick = () => { if (!mr && i < L.length - 1) { i++; draw(); } };
document.onkeydown = e => { if (e.code === "Space") { e.preventDefault(); toggle(); }
  if (e.code === "ArrowRight") $("next").click(); if (e.code === "ArrowLeft") $("prev").click(); };
draw();
</script></body></html>"""


class H(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="text/plain; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/":
            return self._send(200, PAGE.replace("__LINES__", json.dumps(lines())).encode(), "text/html; charset=utf-8")
        m = re.fullmatch(r"/voice/(s\d\d_\w+)\.webm(\?.*)?", self.path)
        if m and (VOICE / f"{m[1]}.webm").exists():
            return self._send(200, (VOICE / f"{m[1]}.webm").read_bytes(), "audio/webm")
        self._send(404, b"not found")

    def do_POST(self):
        m = re.fullmatch(r"/save/(s\d\d_\w+)", self.path)
        ids = {l["id"] for l in json.loads((HERE / "script.json").read_text())}
        if not m or m[1] not in ids:
            return self._send(400, b"unknown line")
        data = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if len(data) < 2000:
            return self._send(400, b"take is empty; check the microphone")
        (VOICE / f"{m[1]}.webm").write_bytes(data)
        print("saved", m[1], len(data), "bytes")
        self._send(200, b"ok")

    def log_message(self, *a):
        pass


print(f"voice booth: http://localhost:{PORT}  (takes go to {VOICE})")
ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
