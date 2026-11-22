/**
 * The MDX kit (components/mdx) and the long-form CSS block are shared by
 * apps/site and apps/learn as identical copies (no npm workspace, and each
 * Docker build only sees its own app). This check fails when they drift.
 * Run from apps/learn: `npm run check-shared`.
 */
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const LEARN = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const SITE = path.resolve(LEARN, '..', 'site');
const LEARN_ONLY = new Set(['Math.tsx']);

const a = path.join(SITE, 'components', 'mdx');
const b = path.join(LEARN, 'components', 'mdx');
const drift = [];
for (const f of fs.readdirSync(a)) {
  const other = path.join(b, f);
  if (!fs.existsSync(other)) drift.push(`missing in learn: components/mdx/${f}`);
  else if (fs.readFileSync(path.join(a, f), 'utf8') !== fs.readFileSync(other, 'utf8')) drift.push(`differs: components/mdx/${f}`);
}
for (const f of fs.readdirSync(b)) {
  if (!LEARN_ONLY.has(f) && !fs.existsSync(path.join(a, f))) drift.push(`missing in site: components/mdx/${f}`);
}

const block = (file) => {
  const css = fs.readFileSync(file, 'utf8');
  const start = css.indexOf('/*\n * Long-form content');
  const end = css.indexOf('/* Lesson-only additions');
  return css.slice(start, end === -1 ? undefined : end).trim();
};
if (block(path.join(SITE, 'app', 'globals.css')) !== block(path.join(LEARN, 'app', 'globals.css'))) {
  drift.push('differs: long-form CSS block in app/globals.css');
}

if (drift.length) {
  console.error(`[shared] drift between apps/site and apps/learn:\n  ${drift.join('\n  ')}`);
  process.exit(1);
}
console.log('[shared] components/mdx and the long-form CSS are in sync');
