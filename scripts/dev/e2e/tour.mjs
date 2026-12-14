// Browser tour of the running stack (stack.sh up): creates a trial company, enters as its owner and visits every
// main screen, taking a screenshot and recording console errors, failed requests (4xx/5xx) and technical text on
// screen. Run: scripts/dev/e2e/tour.sh   Output: scripts/dev/e2e/out/ (screenshots + report.json)
import { chromium } from "playwright";
import fs from "node:fs";
const BASE = process.env.BASE || "http://wfai-e2e-proxy";
const OUT = process.env.OUT || "/out";
fs.mkdirSync(OUT, { recursive: true });
const ROUTES = (process.env.ROUTES || "/,/asistente,/departamento,/empresa,/needs-you,/files,/chats,/agents,/approvals,/catalogo,/crear-agente,/campo,/desarrolladores,/trazas,/tareas,/extracciones,/personas,/settings,/admin,/connections,/skills,/biblioteca,/documentos,/office,/juridico-rrhh,/direccion,/estado").split(",");
const report = { pages: [], trial: null };
const browser = await chromium.launch();
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, locale: "es-ES" });
const page = await ctx.newPage();
let cur = { console: [], failed: [] };
page.on("console", (m) => { if (m.type() === "error") cur.console.push(m.text().slice(0, 300)); });
page.on("pageerror", (e) => cur.console.push("pageerror: " + String(e).slice(0, 300)));
page.on("response", (r) => { if (r.status() >= 400 && !r.url().includes("/_next/")) cur.failed.push(`${r.status()} ${r.request().method()} ${r.url().replace(BASE, "")}`); });
// 1. trial
await page.goto(BASE + "/prueba", { waitUntil: "networkidle" });
await page.screenshot({ path: `${OUT}/00-prueba.png` });
await page.getByTestId("trial-consent").check({ timeout: 30000 });
await page.getByTestId("trial-create").click();
await page.getByTestId("trial-saved").check({ timeout: 30000 });
await page.getByTestId("trial-enter").click();
await page.waitForURL((u) => !u.pathname.startsWith("/prueba"), { timeout: 60000 });
report.trial = { landedAt: page.url(), console: cur.console, failed: cur.failed };
const TECH = /\b(status \d{3}|5\d\d\b|stack trace|TypeError|ReferenceError|undefined is not|null is not|Unexpected token|\{"error"|ECONNREFUSED|panic:|sql:|pq:|pgx)/i;
for (const [i, r] of ROUTES.entries()) {
  cur = { console: [], failed: [] };
  let status = 0, err = null;
  try {
    const resp = await page.goto(BASE + r, { waitUntil: "networkidle", timeout: 60000 });
    status = resp?.status() ?? 0;
    await page.waitForTimeout(1500);
  } catch (e) { err = String(e).slice(0, 200); }
  const text = (await page.locator("body").innerText().catch(() => "")).slice(0, 20000);
  const tech = (text.match(TECH) || [])[0] || null;
  const name = `${String(i + 1).padStart(2, "0")}-${r.replace(/\W+/g, "_") || "root"}`;
  await page.screenshot({ path: `${OUT}/${name}.png`, fullPage: false }).catch(() => {});
  report.pages.push({ route: r, finalUrl: page.url().replace(BASE, ""), status, err, tech, console: cur.console.slice(0, 8), failed: [...new Set(cur.failed)].slice(0, 12), title: await page.title() });
}
fs.writeFileSync(`${OUT}/report.json`, JSON.stringify(report, null, 2));
await browser.close();
const bad = report.pages.filter((p) => p.err || p.tech || p.console.length || p.failed.length || p.status >= 400);
console.log(`pages=${report.pages.length} with_problems=${bad.length}`);
for (const p of bad) console.log(JSON.stringify(p));
