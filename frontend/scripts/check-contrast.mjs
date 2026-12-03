// WCAG 2.1 AA contrast gate for the design tokens in src/index.css.
// Run by `npm run build` (prebuild). Fails the build if any pairing the UI uses drops below its threshold.
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const css = readFileSync(join(dirname(fileURLToPath(import.meta.url)), "../src/index.css"), "utf8");
const tokens = Object.fromEntries([...css.matchAll(/--color-([a-z-]+):\s*(#[0-9a-fA-F]{6})/g)].map((m) => [m[1], m[2]]));

const rgb = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
const lin = (c) => ((c /= 255) <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
const luminance = (hex) => { const [r, g, b] = rgb(hex).map(lin); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
const ratio = (a, b) => { const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x); return (hi + 0.05) / (lo + 0.05); };
const toHex = (v) => "#" + v.map((x) => Math.round(x).toString(16).padStart(2, "0")).join("");
/** `fg` at opacity `alpha` composited over `bg` (what the browser paints for text-x/60 or bg-x/15). */
const over = (fg, alpha, bg) => toHex(rgb(fg).map((c, i) => c * alpha + rgb(bg)[i] * (1 - alpha)));

const need = (name) => { if (!tokens[name]) { console.error(`missing token --color-${name}`); process.exit(2); } return tokens[name]; };
const pages = ["obsidian", "surface", "raised"];
let failed = 0;
const checks = []; // [description, foreground, background, minimum ratio]

for (const fg of ["ink", "muted", "emerald-text", "amber-text", "crimson-text", "violet-text"])
  for (const bg of pages) checks.push([`text ${fg} on ${bg}`, need(fg), need(bg), 4.5]);
// Tinted badge/notice backgrounds: accent at the opacities the UI uses, over each page colour.
for (const [accent, text, alphas] of [["emerald", "emerald-text", [0.15]], ["amber", "amber-text", [0.1, 0.15]],
  ["crimson", "crimson-text", [0.1, 0.15]], ["violet", "violet-text", [0.1, 0.2]]])
  for (const a of alphas) for (const bg of pages)
    checks.push([`text ${text} on ${accent}/${a * 100} over ${bg}`, need(text), over(need(accent), a, need(bg)), 4.5]);
// Solid violet buttons carry white text.
checks.push(["white text on solid violet button", "#ffffff", need("violet"), 4.5]);
// Dimming text with an opacity utility (text-muted/60) silently breaks contrast: forbid it in source.
import { readdirSync, statSync } from "node:fs";
const walk = (dir) => readdirSync(dir).flatMap((f) => { const p = join(dir, f); return statSync(p).isDirectory() ? walk(p) : [p]; });
const srcDir = join(dirname(fileURLToPath(import.meta.url)), "../src");
for (const file of walk(srcDir).filter((f) => /\.(tsx|ts|css)$/.test(f))) {
  for (const m of readFileSync(file, "utf8").matchAll(/\btext-(?:ink|muted|emerald-text|amber-text|crimson-text|violet-text)\/\d+/g))
    { console.log(`FAIL low-opacity text class ${m[0]} in ${file.replace(srcDir, "src")}`); failed++; }
}

// Non-text UI: focus ring and the accent used for progress bars / borders must reach 3:1.
for (const bg of pages) {
  checks.push([`focus ring violet-text on ${bg}`, need("violet-text"), need(bg), 3]);
  checks.push([`progress bar violet on ${bg}`, need("violet"), need(bg), 3]);
}

for (const [what, fg, bg, min] of checks) {
  const r = ratio(fg, bg);
  const ok = r >= min;
  if (!ok) failed++;
  if (!ok || process.argv.includes("--verbose")) console.log(`${ok ? "ok  " : "FAIL"} ${r.toFixed(2).padStart(5)} (min ${min})  ${what}`);
}
console.log(`${checks.length - failed}/${checks.length} contrast checks pass`);
process.exit(failed ? 1 : 0);
