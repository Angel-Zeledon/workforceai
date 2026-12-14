/**
 * check:legal - the legal pages must not go live with holes.
 *
 * Reads lib/legal-entity.ts and lists every field that is empty or still holds a «[...]» marker.
 * With NEXT_PUBLIC_LEGAL_STRICT=1 (production builds) any such field fails the build; without it
 * they are only printed as a warning, and the pages show them highlighted.
 * It also checks that every {{key}} used by a legal document exists in the entity.
 */
import { readFileSync, readdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const strict = process.env.NEXT_PUBLIC_LEGAL_STRICT === '1';
const src = readFileSync(join(root, 'lib/legal-entity.ts'), 'utf8');

const body = src.slice(src.indexOf('export const LEGAL_ENTITY'), src.indexOf('} as const'));
const fields = {};
let key = null;
for (const line of body.split('\n').slice(1)) {
  const open = /^ {2}(\w+): (.*)$/.exec(line);
  if (open) {
    key = open[1];
    fields[key] = [];
    const rest = open[2].trim();
    if (rest !== '{') fields[key].push(rest);
    continue;
  }
  const inner = /^ {4}(?:en|es): (.*)$/.exec(line);
  if (inner && key) fields[key].push(inner[1]);
}

const isBlank = (v) => {
  const m = /^(['"`])(.*)\1,?$/.exec(v.trim());
  if (!m) return false; // an expression such as SALES_EMAIL is a real value
  return m[2].trim() === '' || /\[[^\]]*\]/.test(m[2]);
};

const problems = [];
for (const [k, vals] of Object.entries(fields)) {
  if (vals.length === 0 || vals.some(isBlank)) problems.push(k);
}

const used = new Set();
const dir = join(root, 'lib/legal');
for (const f of readdirSync(dir)) {
  if (!f.endsWith('.ts')) continue;
  for (const m of readFileSync(join(dir, f), 'utf8').matchAll(/\{\{(\w+)\}\}/g)) used.add(m[1]);
}
const unknown = [...used].filter((k) => !(k in fields));

if (unknown.length) {
  console.error(`check:legal: unknown {{keys}} in lib/legal: ${unknown.join(', ')}`);
  process.exit(1);
}
if (problems.length) {
  const msg = `check:legal: lib/legal-entity.ts has empty or placeholder fields: ${problems.join(', ')}`;
  if (strict) {
    console.error(`${msg}\nNEXT_PUBLIC_LEGAL_STRICT=1: refusing to build with holes in the legal pages.`);
    process.exit(1);
  }
  console.warn(`${msg}\n(allowed outside strict mode; they show highlighted on the pages)`);
} else {
  console.log(`check:legal: ok (${Object.keys(fields).length} fields, ${used.size} keys used)`);
}
