// Documentation screenshots of mymlflow Office (es + en), 1440x900 @2x, viewport only, WebP q82.
// Needs the stack (stack.sh up). Run through shots.sh. Env: OUT, ONLY=id,id  LOCALES=es,en  BASE
// For each locale it creates its own trial company (so the demo data and the answers are in that language),
// prepares a few demo facts through the API (agent versions, a pending approval) and walks the screens.
import { chromium } from "playwright";
import sharp from "sharp";
import fs from "node:fs";
const BASE = process.env.BASE || "http://wfai-e2e-proxy";
const OUT = process.env.OUT || "/out";
const LOCALES = (process.env.LOCALES || "es,en").split(",");
const ONLY = (process.env.ONLY || "").split(",").filter(Boolean);
const want = (id) => !ONLY.length || ONLY.includes(id);
const T = {
  es: { chat2: "Necesito revisar un contrato con un proveedor", subject: "Resumen de gastos del mes", chat: "¿Qué puedes hacer por mi departamento esta semana?", mail: "/email Resumen de gastos del mes para el comité", firstAnswer: /Respondió/ },
  en: { chat2: "I need to review a supplier contract", subject: "Monthly expense summary", chat: "What can you do for my department this week?", mail: "/email Monthly expense summary for the committee", firstAnswer: /Answered by|Replied/ },
};
const log = (...a) => console.log(...a);
const browser = await chromium.launch({ args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist", "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--unsafely-treat-insecure-origin-as-secure=http://wfai-e2e-proxy"] });
const done = [], failed = [];

async function tidy(page) {
  // no spinners / skeletons, no toasts, no trial banner
  await page.addStyleTag({ content: `[data-testid=toaster],[data-testid=trial-banner],[data-testid=coin-announcer],[data-testid=push-control],[data-testid=push-status]{display:none!important} *{caret-color:transparent!important}` }).catch(() => {});
  await page.waitForLoadState("networkidle").catch(() => {});
  for (let i = 0; i < 20; i++) {
    const busy = await page.locator('.animate-spin, [role=progressbar], [aria-busy=true], .animate-pulse, .skeleton').count();
    if (!busy) break;
    await page.waitForTimeout(500);
  }
  await page.waitForTimeout(700);
}
async function save(page, locale, id) {
  await tidy(page);
  const png = await page.screenshot({ type: "png", fullPage: false });
  fs.mkdirSync(`${OUT}/${locale}`, { recursive: true });
  await sharp(png).webp({ quality: 82 }).toFile(`${OUT}/${locale}/${id}.webp`);
  done.push(`${locale}/${id}`); log("ok", locale, id);
}
async function go(page, route) { await page.goto(BASE + route, { waitUntil: "networkidle", timeout: 60000 }); await page.waitForTimeout(1200); }

for (const locale of LOCALES) {
  const tx = T[locale];
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2, locale: locale === "es" ? "es-ES" : "en-US", permissions: ["microphone"] });
  await ctx.addInitScript((l) => { try { localStorage.setItem("aiwos.preferences.v1", JSON.stringify({ version: 1, locale: l, localeChosen: true, office3d: true })); localStorage.setItem("aiwos.tour.done", "1"); } catch {} }, locale);
  const page = await ctx.newPage();
  let TOK = ""; page.on("request", (r) => { const a = r.headers()["authorization"]; if (a) TOK = a.replace("Bearer ", ""); });
  const api = async (m, p, body) => {
    const r = await page.request.fetch(BASE + "/api/v1" + p, { method: m, data: body, headers: { "content-type": "application/json", origin: BASE, authorization: "Bearer " + TOK } });
    const t = await r.text(); try { return JSON.parse(t); } catch { return t; }
  };
  const step = async (id, fn) => {
    if (!want(id)) return;
    try { await fn(); } catch (e) { failed.push(`${locale}/${id}: ${String(e).slice(0, 160)}`); log("FAIL", locale, id, String(e).slice(0, 200)); }
  };

  // ---- trial company
  await page.goto(BASE + "/prueba", { waitUntil: "networkidle" });
  await page.getByTestId("trial-consent").check({ timeout: 30000 });
  await page.getByTestId("trial-create").click();
  await page.getByTestId("trial-saved").check({ timeout: 30000 });
  await page.getByTestId("trial-enter").click();
  await page.waitForURL((u) => !u.pathname.startsWith("/prueba"), { timeout: 60000 });
  await page.waitForTimeout(4000);

  // ---- demo facts: agent versions (3 promotions to production => "Volver a esta versión")
  if (want("office-agent-versions")) {
    for (const tone of ["es", "mx", "co"]) {
      await api("PUT", "/agents/assistant/tone", { tone });
      await api("POST", "/agents/assistant/environments/test", {});
      const p = await api("POST", "/agents/assistant/environments/production", { note: "x" });
      if (p?.id) await api("POST", `/promotions/${p.id}/approve`, { reason: locale === "es" ? "Cambio revisado por la dirección de la empresa" : "Change reviewed by the company direction" });
    }
  }

  // ---- chat
  await step("office-chat", async () => {
    await go(page, "/asistente");
    await page.getByTestId("simple-input").fill(tx.chat);
    await page.getByTestId("simple-send").click();
    await page.waitForFunction(() => /(Respondió|Answered|Replied)/.test(document.body.innerText), null, { timeout: 90000 });
    await page.waitForTimeout(8000);
    await save(page, locale, "office-chat");
    // a second, real request so that the traces screen has an execution to open
    await page.getByTestId("nav-new-chat").click().catch(() => {});
    await page.getByTestId("simple-input").waitFor({ timeout: 60000 });
    await page.getByTestId("simple-input").fill(tx.chat2);
    await page.getByTestId("simple-send").click();
    await page.waitForTimeout(25000);
  });
  await step("office-traces", async () => {
    await go(page, "/trazas");
    await page.getByTestId("traces-list").waitFor({ timeout: 40000 });
    await page.getByTestId("traces-list").locator("li button, li").first().click();
    await page.getByTestId("trace-detail").waitFor({ timeout: 20000 });
    await save(page, locale, "office-traces");
  });
  await step("office-department", async () => { await go(page, "/departamento"); await page.waitForTimeout(3500); await save(page, locale, "office-department"); });
  await step("office-company", async () => { await go(page, "/empresa"); await save(page, locale, "office-company"); });
  await step("office-agent-builder", async () => { await go(page, "/crear-agente"); await page.getByTestId("builder-new").click().catch(() => {}); await page.waitForTimeout(1500); await save(page, locale, "office-agent-builder"); });
  await step("office-agent-versions", async () => {
    await go(page, "/agents/assistant?tab=history");
    await page.getByTestId("alm-rollback").scrollIntoViewIfNeeded();
    await save(page, locale, "office-agent-versions");
  });
  await step("office-catalog", async () => { await go(page, "/catalogo"); await save(page, locale, "office-catalog"); });
  await step("office-kits", async () => {
    await go(page, "/catalogo");
    await page.locator("select").nth(0).selectOption("data_engineering");
    await page.waitForTimeout(800);
    await save(page, locale, "office-capability-kits");
  });
  await step("office-warehouse", async () => {
    await go(page, "/connections");
    await page.getByTestId("conn-add").click();
    await page.waitForTimeout(1200);
    await save(page, locale, "office-warehouse");
  });
  await step("office-dlp", async () => {
    await go(page, "/departamento");
    await page.getByTestId("dept-switch").selectOption({ index: 1 });
    await page.waitForTimeout(1500);
    await page.getByTestId("dept-tab-rules").click();
    await page.getByTestId("dlp-panel").waitFor({ timeout: 20000 });
    await page.getByTestId("dlp-panel").evaluate((e) => e.scrollIntoView({ block: "start" }));
    await page.waitForTimeout(800);
    await save(page, locale, "office-dlp");
  });
  await step("office-practice", async () => {
    await go(page, "/departamento");
    await page.getByTestId("dept-switch").selectOption({ index: 1 });
    await page.waitForTimeout(1500);
    await page.getByTestId("dept-tab-start").click();
    await page.getByTestId("start-practice").waitFor({ timeout: 20000 });
    await page.getByTestId("start-practice").evaluate((e) => e.scrollIntoView({ block: "center" }));
    await save(page, locale, "office-practice");
  });
  await step("office-connections", async () => { await go(page, "/connections"); await save(page, locale, "office-connections"); });
  await step("office-mcp", async () => {
    await go(page, "/empresa?tab=seguridad&s=api");
    await page.getByTestId("mcp-connect").scrollIntoViewIfNeeded();
    await save(page, locale, "office-mcp");
  });
  await step("office-templates", async () => { await go(page, "/departamento"); await page.getByTestId("dept-switch").selectOption({ index: 1 }); await page.waitForTimeout(1200);
    await page.getByTestId("dept-tab-folders").click(); await page.waitForTimeout(1500);
    await page.locator("h2, h3").filter({ hasText: /Plantillas del departamento|Department templates/ }).first().evaluate((e) => e.scrollIntoView({ block: "start" })).catch(() => {});
    await save(page, locale, "office-templates"); });
  await step("office-calendar", async () => { await go(page, "/departamento?tab=calendar"); await save(page, locale, "office-calendar"); });
  await step("office-budgets", async () => { await go(page, "/empresa?tab=presupuesto&s=spend"); await save(page, locale, "office-budgets"); });
  await step("office-models", async () => { await go(page, "/empresa?tab=seguridad&s=protection"); await save(page, locale, "office-models"); });
  await step("office-retention", async () => { await go(page, "/empresa?tab=trazabilidad&s=retention"); await save(page, locale, "office-retention"); });
  await step("office-files", async () => { await go(page, "/files"); await save(page, locale, "office-files"); });
  await step("office-settings", async () => { await go(page, "/settings"); await save(page, locale, "office-settings"); });
  await step("office-shop", async () => { await go(page, "/shop"); await save(page, locale, "office-shop"); });
  await step("office-voice", async () => {
    await go(page, "/asistente");
    await page.getByTestId("voice-mode-open").click();
    await page.waitForTimeout(2500);
    await save(page, locale, "office-voice");
  });
  await step("office-switch-app", async () => {
    await go(page, "/asistente");
    await page.getByTestId("nav-account").click();
    await page.waitForTimeout(800);
    await save(page, locale, "office-switch-app");
  });
  // ---- a pending approval (the simulated agent drafts a mail and asks permission); last, so nothing else shows its markers
  await step("office-approvals", async () => {
    await go(page, "/asistente");
    await page.getByTestId("nav-new-chat").click().catch(() => {});
    await page.getByTestId("simple-input").fill(tx.mail);
    await page.getByTestId("simple-send").click();
    await page.waitForTimeout(25000);
    await go(page, "/approvals");
    await page.getByTestId("approvals-page").waitFor();
    await page.evaluate((subject) => {
      const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
      for (let n = w.nextNode(); n; n = w.nextNode()) {
        let v = n.nodeValue;
        v = v.replace(/\[\[[^\]]+\]\]\s*/g, "").replace(/Write an email draft \(do NOT send it on your own: a person approves the sending\):?\s*/g, "").replace(/Structure the request/g, subject).replace(/Draft:\s*/g, "");
        if (v !== n.nodeValue) n.nodeValue = v;
      }
      const h = document.querySelector('[data-testid=nav-history]'); if (h) h.style.display = "none";
    }, tx.subject);
    await save(page, locale, "office-approvals");
  });
  await ctx.close();
}
await browser.close();
console.log("DONE", done.length, "FAILED", failed.length); for (const f of failed) console.log(" -", f);
