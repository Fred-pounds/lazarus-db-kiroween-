// WCAG 2.1 A/AA audit with axe-core in headless Chrome.
//   node scripts/a11y-audit.mjs <baseUrl> <jobId> [<jobId> ...]
// Visits every view for each job, runs axe, prints violations, exits 1 if any are found.
// Monaco editor internals are third-party and excluded; everything we render is audited.
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";
import puppeteer from "puppeteer-core";

const require = createRequire(import.meta.url);
const axeSource = readFileSync(require.resolve("axe-core/axe.min.js"), "utf8");
const [base, ...jobs] = process.argv.slice(2);
if (!base || !jobs.length) { console.error("usage: a11y-audit.mjs <baseUrl> <jobId>..."); process.exit(64); }
const chrome = process.env.CHROME_PATH || "/usr/bin/google-chrome";
const views = ["pipeline", "source", "vulnerabilities", "dna", "specs", "compare", "verification", "counterexamples", "repairs", "report"];
const routes = [{ name: "home", url: `${base}/#/` }];
for (const id of jobs) for (const v of views) routes.push({ name: `${id.slice(0, 8)}/${v}`, url: `${base}/#/jobs/${id}/${v}` });

const browser = await puppeteer.launch({ executablePath: chrome, headless: "new", args: ["--no-sandbox", "--disable-gpu"] });
const results = [];
for (const widths of [[1280, 900], [390, 800]]) {   // desktop and phone widths
  const page = await browser.newPage();
  await page.setViewport({ width: widths[0], height: widths[1] });
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  for (const route of routes) {
    await page.goto(route.url, { waitUntil: "networkidle0", timeout: 60000 });
    await new Promise((r) => setTimeout(r, 1500));                 // lazy Monaco / SSE-driven content
    await page.evaluate(axeSource);
    const out = await page.evaluate(async () => {
      const r = await window.axe.run({ exclude: [[".monaco-editor"], [".monaco-diff-editor"]] },
        { runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"] } });
      return { violations: r.violations.map((v) => ({ id: v.id, impact: v.impact, help: v.help, nodes: v.nodes.length,
        sample: v.nodes.slice(0, 2).map((n) => ({ target: n.target.join(" "), html: n.html.slice(0, 140), why: (n.any[0] || n.all[0] || n.none[0] || {}).message })) })),
        passes: r.passes.length };
    });
    results.push({ route: route.name, width: widths[0], errors: [...errors], ...out });
    errors.length = 0;
  }
  await page.close();
}
await browser.close();

let total = 0;
for (const r of results) {
  total += r.violations.length;
  if (r.violations.length || r.errors.length) {
    console.log(`\n[${r.width}px] ${r.route}: ${r.violations.length} violation type(s), ${r.errors.length} page error(s)`);
    for (const e of r.errors) console.log(`   page error: ${e.slice(0, 160)}`);
    for (const v of r.violations) {
      console.log(`  - ${v.id} (${v.impact}, ${v.nodes} node(s)): ${v.help}`);
      for (const s of v.sample) console.log(`      ${s.target}\n      ${s.html}\n      ${s.why || ""}`);
    }
  }
}
console.log(`\naudited ${results.length} page/width combinations: ${total} violation type(s)`);
process.exit(total ? 1 : 0);
