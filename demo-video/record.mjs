// Records every scene of the demo video as its own MP4, each as long as its narration.
//   node record.mjs [scene ...]        (env: BASE, AUDIO_DIR, BUILD_DIR, CHROME)
import { createRequire } from "node:module";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import path from "node:path";
import { Recorder } from "./recorder.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const require = createRequire(path.join(HERE, "../frontend/package.json"));
const puppeteer = require("puppeteer-core");
const BASE = process.env.BASE || "http://localhost:8010";
const BUILD = process.env.BUILD_DIR || path.join(HERE, "build");
const AUDIO = process.env.AUDIO_DIR || path.join(BUILD, "audio");
const PAD = 0.55;
const only = process.argv.slice(2);
import fs from "node:fs";
// Seconds into each scene at which its visual beats land, timed to the narration (see cues.json).
const CUES = JSON.parse(fs.readFileSync(path.join(HERE, "cues.json"), "utf8"));
let T0 = 0, CUR = "";
const cue = (k, dflt) => CUES[CUR]?.[k] ?? dflt;
// Wait until `sec` seconds into the current scene (no-op if already past it).
const until = (sec) => sleep(Math.max(0, sec * 1000 - (Date.now() - T0)));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const dur = (n) => +execFileSync("ffprobe", ["-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
  path.join(AUDIO, `${n}.wav`)]).toString() + PAD;

async function newJob(sample) {
  const r = await fetch(BASE + "/jobs", { method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify({ source_type: "sample", sample_id: sample }) });
  return (await r.json()).job_id;
}
async function waitDone(id) {
  for (;;) { const j = await (await fetch(`${BASE}/jobs/${id}`)).json();
    if (["VERIFIED", "PARTIALLY_VERIFIED", "FAILED"].includes(j.stage)) return; await sleep(1000); }
}

const browser = await puppeteer.launch({ executablePath: process.env.CHROME || "/usr/bin/google-chrome", headless: "new",
  args: ["--no-sandbox", "--hide-scrollbars", "--force-color-profile=srgb"] });
const page = await browser.newPage();
await page.setViewport({ width: 1440, height: 810, deviceScaleFactor: 4 / 3 });

const scroll = (to, ms) => page.evaluate((to, ms) => new Promise((res) => {
  const m = document.querySelector("main"); const from = m.scrollTop; const t0 = performance.now();
  const ease = (x) => x < .5 ? 2 * x * x : 1 - Math.pow(-2 * x + 2, 2) / 2;
  const step = (t) => { const k = Math.min((t - t0) / ms, 1); m.scrollTop = from + (to - from) * ease(k); k < 1 ? requestAnimationFrame(step) : res(); };
  requestAnimationFrame(step);
}), to, ms);
const clickText = (sel, text, not) => page.evaluate((sel, text, not) => {
  const el = [...document.querySelectorAll(sel)].find((e) => e.textContent.includes(text) && !(not && e.textContent.includes(not)));
  if (!el) throw new Error("no element " + text); el.click();
}, sel, text, not);
// Hash-only navigation does not reload the app, so clear any zoom, spotlight, label and scroll first.
const reset = () => page.evaluate(() => {
  document.getElementById("lz-hl")?.remove(); document.getElementById("lz-lt")?.remove();
  document.body.style.transition = "none"; document.body.style.transform = "none";
  const m = document.querySelector("main"); if (m) m.scrollTop = 0;
}).catch(() => {});
const go = async (url) => {
  await reset(); await page.goto(url, { waitUntil: "networkidle0" }); await sleep(900); await reset(); await sleep(150);
};

// Zoom the page onto the union of the targets and spotlight them.
// target: { text, up = 0, all = false, sel = "*", nth = 0 }  or  { css, frac: [x0, y0, x1, y1] } (fraction of the element)
async function focus(targets, { max = 2.1, ms = 900, pad = 10 } = {}) {
  await page.evaluate((targets, max, ms, pad) => {
    const deepest = (sel, text) => [...document.querySelectorAll(sel)]
      .filter((e) => e.textContent.includes(text) && e.getClientRects().length)
      .filter((e, _, arr) => !arr.some((o) => o !== e && e.contains(o)));
    // Measure the untransformed layout, then animate from the current zoom to the new one.
    const b = document.body; const prev = b.style.transform;
    b.style.transition = "none"; b.style.transform = "none";
    const rects = [];
    for (const t of targets) {
      if (t.css) {
        const r = document.querySelector(t.css).getBoundingClientRect(); const [a, b, c, d] = t.frac || [0, 0, 1, 1];
        rects.push({ left: r.left + r.width * a, top: r.top + r.height * b, right: r.left + r.width * c, bottom: r.top + r.height * d });
        continue;
      }
      let els = deepest(t.sel || "*", t.text);
      if (!els.length) throw new Error("focus: no element for " + t.text);
      els = t.all ? els.slice(0, t.take || els.length) : [els[t.nth || 0]];
      for (let e of els) {
        for (let i = 0; i < (t.up || 0); i++) e = e.parentElement;
        const r = e.getBoundingClientRect();
        rects.push(t.w ? { left: r.left, top: r.top, right: r.left + t.w, bottom: r.bottom } : r);
      }
    }
    const L = Math.min(...rects.map((r) => r.left)) - pad, T = Math.min(...rects.map((r) => r.top)) - pad;
    const R = Math.max(...rects.map((r) => r.right)) + pad, B = Math.max(...rects.map((r) => r.bottom)) + pad;
    const vw = innerWidth, vh = innerHeight;
    const s = Math.max(1, Math.min(max, (vw * 0.92) / (R - L), (vh * 0.80) / (B - T)));
    const cx = (L + R) / 2, cy = (T + B) / 2;
    const tx = Math.min(0, Math.max(vw - vw * s, vw / 2 - cx * s)), ty = Math.min(0, Math.max(vh - vh * s, vh * 0.46 - cy * s));
    b.style.transformOrigin = "0 0"; b.style.transform = prev; void b.offsetWidth;
    b.style.transition = `transform ${ms}ms cubic-bezier(.2,.7,.2,1)`;
    b.style.transform = `translate(${tx}px, ${ty}px) scale(${s})`;
    document.getElementById("lz-hl")?.remove();
    const h = document.createElement("div"); h.id = "lz-hl";
    Object.assign(h.style, { position: "absolute", left: L + "px", top: T + "px", width: R - L + "px", height: B - T + "px",
      border: "2px solid #fbbf24", borderRadius: "10px", boxShadow: "0 0 0 9999px rgba(5,5,10,.55), 0 0 26px rgba(251,191,36,.45)",
      opacity: "0", transition: "opacity 500ms ease " + Math.round(ms * 0.6) + "ms", pointerEvents: "none", zIndex: 9999 });
    b.appendChild(h); requestAnimationFrame(() => { h.style.opacity = "1"; });
  }, targets, max, ms, pad);
  await sleep(ms);
}
const unfocus = (ms = 700) => page.evaluate((ms) => {
  const h = document.getElementById("lz-hl"); if (h) h.style.opacity = "0";
  document.body.style.transition = `transform ${ms}ms cubic-bezier(.2,.7,.2,1)`; document.body.style.transform = "none";
}, ms).then(() => sleep(ms));

// Stage label, bottom-left, not affected by the zoom.
const label = (kicker, title) => page.evaluate((kicker, title) => {
  document.getElementById("lz-lt")?.remove();
  const d = document.createElement("div"); d.id = "lz-lt";
  d.innerHTML = `<div style="font:600 11px/1 'DejaVu Sans Mono',monospace;letter-spacing:2px;color:#34d399;text-transform:uppercase">${kicker}</div>
    <div style="font:700 20px/1.2 'DejaVu Sans',sans-serif;color:#fff;margin-top:6px">${title}</div>`;
  Object.assign(d.style, { position: "fixed", left: "26px", top: "62px", padding: "12px 18px 12px 16px", zIndex: 10000,
    background: "rgba(10,9,16,.88)", borderLeft: "3px solid #34d399", borderRadius: "8px", boxShadow: "0 8px 30px rgba(0,0,0,.5)",
    opacity: "0", transform: "translateY(-6px)", transition: "opacity .5s ease, transform .5s ease" });
  document.documentElement.appendChild(d);
  requestAnimationFrame(() => { d.style.opacity = "1"; d.style.transform = "none"; });
}, kicker, title);

async function scene(name, setup, body, file = name, d = dur(name)) {
  if (only.length && !only.includes(name)) return;
  await setup();
  const rec = new Recorder(page); await rec.start(path.join(BUILD, "frames", file));
  const t0 = Date.now(); T0 = t0; CUR = name;
  await body(d);
  const left = d * 1000 - (Date.now() - t0); if (left > 0) await sleep(left);
  await rec.stop(path.join(BUILD, "clips", `${file}.mp4`), d);
  console.log("recorded", file, d.toFixed(2));
}
execFileSync("mkdir", ["-p", path.join(BUILD, "clips"), path.join(BUILD, "frames")]);
const card = (c, extra = "") => `file://${HERE}/cards.html?c=${c}${extra}`;

let live = null;
const needLive = async () => { if (!live) { live = await newJob("inventory-orders"); } await waitDone(live); };
// Scroll the main pane so the element containing `text` sits near the top.
const scrollToText = (text, sel = "*", nth = 0, top = 140, ms = 1200) => page.evaluate((text, sel, nth) => {
  const els = [...document.querySelectorAll(sel)].filter((e) => e.textContent.includes(text) && e.getClientRects().length)
    .filter((e, _, arr) => !arr.some((o) => o !== e && e.contains(o)));
  if (!els[nth]) throw new Error("scrollToText: no element for " + text);
  const m = document.querySelector("main");
  return m.scrollTop + els[nth].getBoundingClientRect().top - m.getBoundingClientRect().top;
}, text, sel, nth).then((y) => scroll(Math.max(0, y - top), ms));

// Motion cards: the page holds still until start() is called, the instant capture begins, so cues are exact.
const intro = (c) => `file://${HERE}/intro.html?c=${c}&hold=1&cues=${encodeURIComponent(JSON.stringify(CUES[c === "hook" ? "s01_hook" : c === "problem" ? "s02_problem" : "s03_solution"]))}`;
const startPage = () => page.evaluate(() => window.start());
await scene("s01_hook", () => go(intro("hook")), startPage);
await scene("s02_problem", () => go(intro("problem")), startPage);
await scene("s03_solution", () => go(intro("solution")), startPage);

await scene("s04_pipeline", () => go(`${BASE}/#/`), async (d) => {
  await label("Example workflow", "Inventory &amp; orders app · Python 2 + SQLite");
  await sleep(1400);
  await clickText("button", "Inventory & Orders", "Controlled"); await sleep(600);
  await clickText("button", "Start with selected sample"); await sleep(1200);
  live = page.url().match(/jobs\/([^/]+)/)[1];
  await label("Example workflow", "Six stages, streamed live");
  // leave the last ~4.5 s of the line for the findings zoom, however long the take is
  const t0 = Date.now(), stream = Math.max(1500, (cue("FLAGS", d - 4.5) - 1.6 - 3.2) * 1000);
  await scroll(450, Math.min(1600, stream * 0.6));
  const left = stream - (Date.now() - t0); if (left > 0) await sleep(left);
  await go(`${BASE}/#/jobs/${live}/vulnerabilities`);
  await label("Stage 1 · Static autopsy", "No AI. No execution.");
  await until(cue("FLAGS", 0) - 0.4);
  await focus([{ text: "Findings (2)", up: 2 }], { max: 1.7 });
});
await needLive();

await scene("s05_rules", () => go(`${BASE}/#/jobs/${live}/dna`), async (d) => {
  await label("Stage 2 · Software DNA", "Business rules, with evidence");
  await sleep(900);
  await focus([{ text: "Quantity Discount Tiers", up: 3 }], { max: 1.6 });
  await until(cue("SPECS", d * 0.45) - 1.2);
  await go(`${BASE}/#/jobs/${live}/specs`);
  await label("Stage 3 · Kiro specs", "requirements.md · design.md · tasks.md");
  await clickText("button[role=tab]", "tasks.md"); await sleep(600);
  await focus([{ text: "Implementation Checklist", up: 1 }], { max: 1.5 });
});
await scene("s06_verify", () => go(`${BASE}/#/jobs/${live}/verification`), async (d) => {
  await label("Stage 5 · Differential verification", "Original on Python 2.7 vs the AI's port");
  await sleep(600); await scrollToText("What the modern port changed", "*", 0, 40, 1200); await sleep(300);
  await focus([{ css: "[data-impact=headline]" }], { max: 2.0 });
  await until(cue("NUM", d * 0.7) - 0.7);
  await focus([{ css: "[data-impact=changed]" }], { max: 2.8 });
  await until(cue("TABLE", d * 0.85) - 0.5);
  await focus([{ css: "[data-impact=table]" }], { max: 1.6 });
});
await scene("s07_cex", () => go(`${BASE}/#/jobs/${live}/counterexamples`), async (d) => {
  await label("Counterexamples", "Minimized, saved as regression tests");
  await sleep(1800); await scroll(250, 1200);
  await until(cue("CRASH", 3) - 0.6);
  await focus([{ text: "InvalidRequestError", up: 1 }, { text: "Statement is not an insert", up: 1 }], { max: 2.2 });
});
await scene("s08_repair", () => go(`${BASE}/#/jobs/${live}/repairs`), async (d) => {
  await label("Stage 6 · Repair", "Accepted only if every saved test still passes");
  await sleep(700); await scrollToText("Attempt 4", "*", 0, 30, 1500); await sleep(300);
  await focus([{ text: "Attempt 4", up: 2 }], { max: 1.7 });
  await until(cue("ONELINE", d * 0.62) - 0.6);
  await focus([{ text: '"RETURNING id"', up: 0 }, { text: "result.fetchone()[0]", up: 0 }], { max: 2.4 });
});
await scene("s09_review", () => go(`${BASE}/#/jobs/${live}/verification`), async (d) => {
  await label("Honest results", "What it can't fix safely, it flags");
  await sleep(500); await scrollToText("What the modern port changed", "*", 0, 40, 1000);
  await until(cue("REJECTED", 2) - 0.6);
  await focus([{ css: '[data-op="round_currency"]' }, { css: '[data-op="get_product"]' }], { max: 1.8 });
  await until(cue("FLAGGED", d * 0.6) - 0.6);
  await focus([{ css: "[data-impact=headline]" }], { max: 2.0 });
});
await scene("s10_kiro", () => go(`file://${BUILD}/kiro.html?hold=1&d=${dur("s10_kiro").toFixed(2)}&cues=${encodeURIComponent(JSON.stringify(CUES.s10_kiro))}`), startPage);

if (!only.length || only.includes("s11_outro")) {
  const d = dur("s11_outro"); const first = CUES.s11_outro?.OUTRO ?? Math.min(5.2, d * 0.55);
  await scene("s11_outro", () => go(`${BASE}/#/jobs/${live}/report`), async () => {
    await label("Resurrection report", "Everything, with the evidence");
    await sleep(600); await focus([{ text: "Download resurrection ZIP", up: 1 }], { max: 2.0 });
  }, "s12a", first);
  await scene("s11_outro", () => go(card("outro")), async () => {}, "s12b", d - first + 1.6);
}
await browser.close();
