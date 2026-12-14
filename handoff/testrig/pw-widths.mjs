// Responsive audit: screenshots + overflow / touch-target report at five widths.
//   node pw-widths.mjs <web_base> <email> <password> <shots_dir> [path1,path2,...]
// Run it inside mcr.microsoft.com/playwright against a running stack (same way image-smoke.sh --ui runs
// pw-smoke.mjs). For every page and width it saves <shots_dir>/<width>/<page>.png and prints
//   AUDIT <width> <path> overflowX=<px> smallTargets=<n> [first offenders]
// Exit 1 only when a page crashes; overflow and small targets are findings, not failures.
// It also checks the PWA basics once: manifest link + manifest fields, service worker registered.
import { createRequire } from 'node:module';
import fs from 'node:fs';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright');
const [base, email, password, shots, pathsArg] = process.argv.slice(2);
const WIDTHS = [360, 390, 768, 1024, 1440];
const PATHS = (pathsArg ? pathsArg.split(',') : ['/go/home', '/go/inbox', '/go/monitoring', '/go/approvals', '/go/runs', '/go/deployments', '/go/pipelines', '/go/data', '/go/models', '/go/settings', '/go/knowledge', '/go/projects']);
let crashed = 0;

const browser = await chromium.launch();
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
const page = await ctx.newPage();
const errors = [];
page.on('pageerror', (e) => errors.push(String(e).slice(0, 200)));

await page.goto(base + '/', { waitUntil: 'networkidle', timeout: 60000 });
await page.locator('input[type="email"], input[name="email"]').first().fill(email);
await page.locator('input[type="password"]').first().fill(password);
await page.locator('button[type="submit"]').first().click();
await page.waitForFunction(() => !document.querySelector('input[type="password"]'), null, { timeout: 30000 });
await page.waitForLoadState('networkidle');

// PWA basics.
const manifestHref = await page.locator('link[rel="manifest"]').getAttribute('href');
const manifest = await (await page.request.get(base + manifestHref)).json();
console.log('PWA manifest', manifest.display, manifest.start_url, `icons=${manifest.icons?.length}`, `shortcuts=${manifest.shortcuts?.length}`);
const sw = await page.evaluate(async () => ('serviceWorker' in navigator ? !!(await navigator.serviceWorker.getRegistration()) : false));
console.log('PWA service worker registered', sw);
const swHeaders = (await page.request.get(base + '/sw.js')).headers();
console.log('PWA sw.js cache-control', swHeaders['cache-control']);

for (const width of WIDTHS) {
  const dir = `${shots}/${width}`;
  fs.mkdirSync(dir, { recursive: true });
  await page.setViewportSize({ width, height: width < 768 ? 800 : 900 });
  for (const p of PATHS) {
    try {
      await page.goto(base + p, { waitUntil: 'networkidle', timeout: 60000 });
      const r = await page.evaluate((w) => {
        const doc = document.documentElement;
        const overflow = Math.max(0, doc.scrollWidth - doc.clientWidth);
        const small = [];
        if (w <= 768) {
          for (const el of document.querySelectorAll('a[href], button, [role="button"], input, select, summary')) {
            const b = el.getBoundingClientRect();
            if (b.width === 0 || b.height === 0) continue;
            if (b.height < 44 && b.width < 44) small.push((el.getAttribute('aria-label') || el.textContent || el.tagName).trim().slice(0, 30));
          }
        }
        return { overflow, small: small.length, sample: small.slice(0, 4) };
      }, width);
      const name = p.replace(/[^a-z0-9]+/gi, '_').replace(/^_|_$/g, '') || 'root';
      await page.screenshot({ path: `${dir}/${name}.png`, fullPage: true });
      console.log(`AUDIT ${width} ${p} overflowX=${r.overflow} smallTargets=${r.small}${r.small ? ' ' + JSON.stringify(r.sample) : ''}`);
    } catch (e) {
      crashed++;
      console.log(`AUDIT ${width} ${p} CRASH ${String(e).slice(0, 160)}`);
    }
  }
}
if (errors.length) console.log('PAGEERRORS', errors.slice(0, 10));
await browser.close();
process.exit(crashed ? 1 : 0);
