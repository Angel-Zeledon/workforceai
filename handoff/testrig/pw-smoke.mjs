// Browser smoke against the image-smoke stack (run by image-smoke.sh --ui inside mcr.microsoft.com/playwright).
//   node pw-smoke.mjs <web_base> <email> <password> <shots_dir>
// Logs in through the real login form, checks the app shell renders, visits the main pages, and fails on
// uncaught page errors / failed same-origin API calls (5xx). Prints `STEP <name> PASS|FAIL`.
import { createRequire } from 'node:module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright');
const [base, email, password, shots] = process.argv.slice(2);
let failed = 0;
const step = (n, ok, d = '') => { console.log(`STEP ${n} ${ok ? 'PASS' : 'FAIL'} ${String(d).slice(0, 200)}`); if (!ok) failed++; };

const browser = await chromium.launch();
const page = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage();
const errors = [], bad = [];
page.on('pageerror', (e) => errors.push(String(e).slice(0, 200)));
page.on('response', (r) => { if (r.url().startsWith(base) && r.status() >= 500) bad.push(`${r.status()} ${r.url()}`); });

try {
  await page.goto(base + '/', { waitUntil: 'networkidle', timeout: 60000 });
  await page.screenshot({ path: `${shots}/01-landing.png` });
  const emailBox = page.locator('input[type="email"], input[name="email"]').first();
  await emailBox.waitFor({ timeout: 30000 });
  step('login page renders', true, page.url());
  await emailBox.fill(email);
  await page.locator('input[type="password"]').first().fill(password);
  await page.locator('button[type="submit"]').first().click();
  await page.waitForFunction(() => !document.querySelector('input[type="password"]'), null, { timeout: 30000 });
  await page.waitForLoadState('networkidle');
  await page.screenshot({ path: `${shots}/02-after-login.png` });
  step('login ok, app shell shown', (await page.locator('nav, aside, [role="navigation"]').count()) > 0, page.url());
  const links = await page.locator('a[href^="/"]').evaluateAll((as) => [...new Set(as.map((a) => a.getAttribute('href')))].slice(0, 8));
  let i = 3;
  for (const href of links) {
    await page.goto(base + href, { waitUntil: 'networkidle', timeout: 60000 });
    await page.screenshot({ path: `${shots}/${String(i++).padStart(2, '0')}-page.png` });
    const empty = (await page.locator('#root').innerText()).trim().length === 0;
    step(`page ${href} renders`, !empty);
  }
} catch (e) {
  step('browser flow', false, e);
}
step('no uncaught page errors', errors.length === 0, errors.join(' | '));
step('no 5xx from same-origin calls', bad.length === 0, bad.join(' | '));
await browser.close();
console.log(failed ? 'UI SMOKE FAILED' : 'UI SMOKE ALL OK');
process.exit(failed ? 1 : 0);
