/**
 * The certification flow in a real browser, as a brand-new learner.
 *
 *   # 1. a throwaway API (see the file): mails in memory, fresh database
 *   python services/api/tests/e2e_academy_server.py 8111 http://localhost:3022
 *   # 2. the site, built against it
 *   NEXT_PUBLIC_ACADEMY_API=http://localhost:8111/api/v1/academy npm run build
 *   # 3. the walk (PLAYWRIGHT = path of an installed `playwright` package)
 *   PLAYWRIGHT=/path/to/node_modules/playwright node e2e/certification.mjs [shots-dir]
 *
 * Serves ./out like nginx.site.conf does (one page for every certificate ID).
 */
import assert from 'node:assert/strict';
import fs from 'node:fs';
import http from 'node:http';
import { createRequire } from 'node:module';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT ?? 'playwright');
const OUT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', 'out');
const API = process.env.ACADEMY_E2E_API ?? 'http://localhost:8111';
const SITE = 'http://localhost:3022';
const SHOTS = process.argv[2];
// New addresses every run: one exam per email in 24 hours.
const [GRACE, ALAN, KAT] = ['grace', 'alan', 'kat'].map((n) => `${n}-${Date.now().toString(36)}@example.com`);
const TYPES = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript', '.css': 'text/css', '.json': 'application/json', '.woff2': 'font/woff2', '.png': 'image/png', '.svg': 'image/svg+xml', '.xml': 'application/xml', '.txt': 'text/plain' };

const server = http.createServer((req, res) => {
  let p = decodeURIComponent(new URL(req.url, SITE).pathname);
  const cert = /^\/(training\/certificate|capacitacion\/certificado)\/[^/]+\/?$/.exec(p);
  if (cert) p = `/${cert[1]}/`;
  let f = path.join(OUT, p);
  if (fs.existsSync(f) && fs.statSync(f).isDirectory()) f = path.join(f, 'index.html');
  if (!f.startsWith(OUT) || !fs.existsSync(f)) {
    res.writeHead(404).end('not found');
    return;
  }
  res.writeHead(200, { 'Content-Type': TYPES[path.extname(f)] ?? 'application/octet-stream' });
  fs.createReadStream(f).pipe(res);
});
await new Promise((r) => server.listen(3022, r));

const get = async (p, method = 'GET') => (await fetch(`${API}/__e2e__${p}`, { method })).json();
const lastCode = async (to) => {
  const mails = (await get('/mails')).filter((m) => m.to === to && /\d{6}/.test(m.subject));
  return /(\d{6})/.exec(mails.at(-1).subject)[1];
};
const browser = await chromium.launch();
const shot = async (page, name) => SHOTS && page.screenshot({ path: path.join(SHOTS, `${name}.png`), fullPage: true });
const step = (s) => console.log(`ok - ${s}`);

/** Name + email + code on the exam page, as someone who never opened a lesson. */
async function enter(page, who, email, es = true) {
  await page.getByRole('textbox', { name: es ? 'Tu nombre completo' : 'Your full name' }).fill(who);
  await page.getByRole('textbox', { name: es ? 'Tu correo' : 'Your email' }).fill(email);
  await page.getByRole('button', { name: es ? 'Enviarme el código' : 'Send me the code' }).click();
  const code = page.getByRole('textbox', { name: es ? 'Código de 6 dígitos' : '6-digit code' });
  await code.waitFor(); // the mail is sent by then
  return code;
}

async function begin(page, es = true) {
  const started = page.waitForResponse((r) => r.request().method() === 'POST' && r.url().endsWith('/attempts'));
  await page.getByRole('button', { name: es ? 'Empezar el examen' : 'Start the exam' }).click();
  return (await started).json();
}

/** Answer the question on screen right or wrong, by its text. */
async function answer(page, right, good) {
  const prompt = (await page.locator('legend span').first().innerText()).trim();
  const key = Object.keys(right).find((k) => k.replace(/\s+/g, ' ').trim() === prompt.replace(/\s+/g, ' '));
  assert.ok(key, `question not in the bank: ${prompt}`);
  const labels = page.locator('fieldset label');
  const texts = (await labels.allInnerTexts()).map((t) => t.replace(/\s+/g, ' ').trim());
  const want = right[key].map((t) => t.replace(/\s+/g, ' ').trim());
  const picks = good ? want : [texts.find((t) => !want.includes(t))];
  for (const t of picks) await labels.nth(texts.indexOf(t)).click();
}

try {
  // ---- 1. finding the exam: header, home, catalog, course page, phone
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 }, acceptDownloads: true });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
  for (const [p, exam, label, cta] of [
    ['/es/', '/capacitacion/examen/', 'Certificación', 'Hacer el examen'],
    ['/es/courses/', '/capacitacion/examen/', 'Certificación', 'Hacer el examen'],
    ['/es/courses/foundations/', '/capacitacion/examen/', 'Certificación', 'Hacer el examen'],
    ['/es/courses/foundations/navigation/open-the-demo/', '/capacitacion/examen/', 'Certificación', 'Hacer el examen'],
    ['/', '/training/exam/', 'Certification', 'Take the exam'],
    ['/courses/', '/training/exam/', 'Certification', 'Take the exam'],
    ['/courses/foundations/', '/training/exam/', 'Certification', 'Take the exam'],
  ]) {
    await page.goto(SITE + p, { waitUntil: 'networkidle' });
    assert.equal(await page.locator('header nav').getByRole('link', { name: label, exact: true }).getAttribute('href'), exam, p);
    assert.equal(await page.locator('main').getByRole('link', { name: cta }).first().getAttribute('href'), exam, p);
    const text = await page.locator('body').innerText();
    assert.ok(!/desbloque|unlock|examen final|final exam/i.test(text), `gate wording on ${p}`);
    await shot(page, `entry${p.replaceAll('/', '_')}`);
  }
  step('every page links straight to the exam, with no lock and no progress');

  const phone = await browser.newContext({ viewport: { width: 375, height: 800 } });
  const small = await phone.newPage();
  for (const p of ['/es/', '/es/courses/foundations/', '/capacitacion/examen/', '/capacitacion/certificado/']) {
    await small.goto(SITE + p, { waitUntil: 'networkidle' });
    assert.ok(await small.locator('nav').getByRole('link', { name: 'Certificación', exact: true }).last().isVisible(), p);
    const over = await small.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    assert.ok(over <= 0, `${p} overflows by ${over}px at 375px`);
    await shot(small, `phone${p.replaceAll('/', '_')}`);
  }
  step('phone: Certification in the nav, no sideways scroll');

  for (const p of ['/training/', '/capacitacion/', '/courses/foundations/exam/', '/es/courses/foundations/exam/']) {
    assert.equal((await page.goto(SITE + p)).status(), 200, p);
  }

  // ---- 2. the code: wrong, resent, then right
  await page.goto(`${SITE}/es/`);
  await page.locator('header nav').getByRole('link', { name: 'Certificación', exact: true }).click();
  await page.waitForURL('**/capacitacion/examen/');
  const code = await enter(page, 'Grace Hopper', GRACE);
  await shot(page, 'code');
  const good = await lastCode(GRACE);
  await code.fill(good === '000000' ? '111111' : '000000');
  await page.getByRole('button', { name: 'Continuar' }).click();
  await page.getByText('Ese código no es correcto o ya venció').waitFor();
  // Pasted with spaces, as some mail clients show it.
  await code.focus();
  await page.evaluate((t) => {
    const el = document.activeElement;
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(el, t);
    el.dispatchEvent(new Event('input', { bubbles: true }));
  }, good.split('').join('  '));
  assert.equal(await code.inputValue(), good);
  await page.getByRole('button', { name: 'Continuar' }).click();
  await page.getByRole('heading', { name: 'Antes de empezar' }).waitFor();
  step('6-digit code: wrong says so, a spaced paste works, then the rules');

  // ---- 3. the exam with zero progress: navigate, autosave, resume
  const rules = await page.locator('main').innerText();
  for (const t of ['Son 30 preguntas y tienes 60 minutos', 'Apruebas con 24 respuestas correctas', 'a las 24 horas']) assert.ok(rules.includes(t), t);
  await shot(page, 'rules');
  const attempt = await begin(page);
  assert.equal(attempt.questions.length, 30);
  const right = await get(`/right/${attempt.id}`);
  const next = page.getByRole('button', { name: 'Siguiente' });
  for (let i = 0; i < 10; i++) {
    await answer(page, right, true);
    await next.click();
  }
  await page.waitForResponse((r) => r.request().method() === 'PUT' && r.url().endsWith('/answers') && r.ok());
  await shot(page, 'question');
  await page.reload({ waitUntil: 'networkidle' });
  await page.getByRole('button', { name: 'Seguir con el examen' }).click();
  await page.getByRole('button', { name: 'Pregunta 10: respondida' }).waitFor();
  await page.getByRole('button', { name: 'Pregunta 11: sin responder' }).click();
  step('started with no progress; answers come back after a reload');

  // offline: the note shows, and the answers go when the connection is back
  await page.route('**/answers', (r) => r.abort());
  await answer(page, right, true);
  await page.getByText('Sin conexión por ahora').waitFor();
  await page.unroute('**/answers');
  await page.getByText('Sin conexión por ahora').waitFor({ state: 'detached', timeout: 15000 });
  step('offline is said, and the answers are sent when it is back');

  for (let i = 11; i < 29; i++) {
    await next.click();
    await answer(page, right, i < 28);
  }
  await next.click();
  await page.getByRole('button', { name: 'Entregar el examen' }).click();
  await page.getByText('Te queda 1 pregunta sin responder').waitFor();
  await shot(page, 'confirm');
  await page.getByRole('button', { name: 'Seguir respondiendo' }).click();
  await answer(page, right, true);
  await page.getByRole('button', { name: 'Entregar el examen' }).click();
  await page.getByRole('button', { name: 'Sí, entregar' }).click();
  await page.getByRole('heading', { name: '¡Aprobaste! Ya tienes tu certificado.' }).waitFor();
  const res = await page.locator('main').innerText();
  assert.ok(!res.includes('Antes de empezar'), 'the exam is not offered under its own result');
  assert.ok(res.includes('29 / 30') && res.includes('Por tema'), 'score and topics');
  const id = /MLF-[0-9A-Z]{4}-[0-9A-Z]{4}/.exec(res)[0];
  await shot(page, 'passed');
  step(`passed 29/30 with certificate ${id}`);

  const mails = await get('/mails');
  const mail = mails.find((m) => m.to === GRACE && m.subject === 'Tu certificado de usuario de Mymlflow');
  assert.deepEqual(mail.attachments, [`mlflow-certificate-${id}.pdf`]);
  assert.ok(mail.text.includes(`/capacitacion/certificado/${id}`));
  const [dl] = await Promise.all([page.waitForEvent('download'), page.getByRole('button', { name: 'Descargar certificado (PDF)' }).click()]);
  assert.equal(dl.suggestedFilename(), `mlflow-certificate-${id}.pdf`);
  if (SHOTS) await dl.saveAs(path.join(SHOTS, 'certificate.pdf'));
  step('PDF downloads and was mailed');

  assert.equal(await page.evaluate(() => document.documentElement.lang), 'es');
  await page.getByRole('link', { name: 'Ver mi certificado' }).click();
  await page.getByText('Certificado válido').waitFor();
  assert.ok(page.url().includes(`/capacitacion/certificado/${id}`));
  step('View my certificate opens the public page');

  // ---- 4. the public certificate, from a browser that never signed in
  const anon = await (await browser.newContext({ viewport: { width: 1200, height: 900 } })).newPage();
  await anon.goto(`${SITE}/capacitacion/certificado/${id}`, { waitUntil: 'networkidle' });
  const sheet = await anon.locator('article').innerText();
  for (const t of ['Certificado de usuario de Mymlflow', 'Grace Hopper', GRACE, 'aprobó el examen de certificación', 'Resultado: 97 %', id]) {
    assert.ok(sheet.includes(t), `certificate page: ${t}`);
  }
  assert.ok(await anon.getByText('Certificado válido').isVisible());
  assert.ok(!(await anon.getByLabel('Código del certificado').isVisible()), 'no lookup form over a valid certificate');
  await shot(anon, 'certificate-page');
  await anon.locator('header').getByRole('link', { name: 'en', exact: true }).click();
  await anon.waitForURL(`**/training/certificate/${id}**`);
  await anon.getByText('Valid certificate').waitFor();
  await anon.goto(`${SITE}/capacitacion/certificado/MLF-0000-0000`, { waitUntil: 'networkidle' });
  await anon.getByText('No hay ningún certificado con este código').waitFor();
  await anon.getByLabel('Código del certificado').fill(id.toLowerCase());
  await anon.getByRole('button', { name: 'Verificar', exact: true }).click();
  await anon.getByText('Certificado válido').waitFor();
  step('public certificate page: valid, both languages, unknown ID, lookup by ID');

  await page.goto(`${SITE}/capacitacion/examen/`, { waitUntil: 'networkidle' });
  assert.ok(!(await page.getByRole('button', { name: 'Empezar el examen' }).isVisible()), 'a certified learner is not offered the exam again');

  // ---- 5. failing (en): next attempt date, then time running out, then erase
  const ctx2 = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const p2 = await ctx2.newPage();
  p2.on('pageerror', (e) => errors.push(e.message));
  await p2.goto(`${SITE}/training/exam/`, { waitUntil: 'networkidle' });
  await shot(p2, 'exam-en');
  let c2 = await enter(p2, 'Alan Turing', ALAN, false);
  await c2.fill(await lastCode(ALAN));
  await p2.getByRole('button', { name: 'Continue', exact: true }).click();
  await p2.getByRole('heading', { name: 'Before you start' }).waitFor();
  await begin(p2, false);
  await p2.getByRole('button', { name: 'Question 30: unanswered' }).click();
  await p2.getByRole('button', { name: 'Submit the exam' }).click();
  await p2.getByText('You have 30 unanswered questions').waitFor();
  await p2.getByRole('button', { name: 'Submit anyway' }).click();
  await p2.getByRole('heading', { name: 'Not this time.' }).waitFor();
  await p2.getByText('You can try again from').first().waitFor();
  assert.ok((await p2.locator('main').innerText()).includes('0 / 30'));
  await shot(p2, 'failed');
  await p2.reload({ waitUntil: 'networkidle' });
  await p2.getByText('You can try again from').first().waitFor();
  assert.ok(!(await p2.getByRole('button', { name: 'Start the exam' }).isVisible()));
  step('failed: score by topic and the next attempt date, also after a reload');

  await p2.getByRole('button', { name: 'Erase my data' }).click();
  await p2.getByRole('button', { name: 'Yes, erase everything' }).click();
  await p2.getByText('Done: your data was erased.').waitFor();
  c2 = await enter(p2, 'Alan Turing', ALAN, false);
  await c2.fill(await lastCode(ALAN));
  await p2.getByRole('button', { name: 'Continue', exact: true }).click();
  await p2.getByRole('heading', { name: 'You have used your attempt for now.' }).waitFor();
  step('erase my data works and does not buy a new attempt');

  const p3 = await (await browser.newContext()).newPage();
  await p3.goto(`${SITE}/capacitacion/examen/`, { waitUntil: 'networkidle' });
  const c3 = await enter(p3, 'Katherine Johnson', KAT);
  await c3.fill(await lastCode(KAT));
  await p3.getByRole('button', { name: 'Continuar' }).click();
  await p3.getByRole('heading', { name: 'Antes de empezar' }).waitFor();
  const a3 = await begin(p3);
  const r3 = await get(`/right/${a3.id}`);
  for (let i = 0; i < 30; i++) {
    await answer(p3, r3, true);
    if (i < 29) await p3.getByRole('button', { name: 'Siguiente' }).click();
  }
  await p3.waitForResponse((r) => r.request().method() === 'PUT' && r.url().endsWith('/answers') && r.ok());
  await p3.waitForTimeout(1500);
  await get(`/expire/${a3.id}`, 'POST');
  await p3.reload({ waitUntil: 'networkidle' });
  await p3.getByRole('heading', { name: '¡Aprobaste!' }).waitFor();
  await p3.getByText('Tu examen se cerró al terminar el tiempo').waitFor();
  step('an exam whose time ran out is graded with the saved answers');

  assert.deepEqual(errors, []);
  console.log('all good');
} finally {
  await browser.close();
  server.close();
}
