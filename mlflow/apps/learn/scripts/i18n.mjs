/**
 * Translation status for MDX content (identical script in apps/site and apps/learn).
 *
 *   node scripts/i18n.mjs status            missing / stale / ok per locale (exit 0)
 *   node scripts/i18n.mjs status --strict   exit 1 if anything is missing or stale
 *   node scripts/i18n.mjs stamp <slug>      after translating: write the English
 *                                           source hash into the es file's
 *                                           `sourceHash` frontmatter key
 *
 * A translation is "stale" when the English file changed after it was
 * stamped (its sha1 no longer matches `sourceHash`). Untranslated pages are
 * served in English with a notice, so missing pages never break the build.
 */
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const APP = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const CONTENT = fs.existsSync(path.join(APP, 'content', 'lessons'))
  ? path.join(APP, 'content', 'lessons')
  : path.join(APP, 'content', 'docs');
const TARGETS = ['es'];

function walk(dir) {
  if (!fs.existsSync(dir)) return [];
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    const p = path.join(dir, e.name);
    return e.isDirectory() ? walk(p) : e.name.endsWith('.mdx') ? [p] : [];
  });
}

const sha1 = (file) => crypto.createHash('sha1').update(fs.readFileSync(file)).digest('hex').slice(0, 12);
const slugOf = (base, file) => path.relative(base, file).replace(/\\/g, '/').replace(/\.mdx$/, '');

function readHash(file) {
  const m = /^---[\s\S]*?^sourceHash:\s*"?([0-9a-f]+)"?\s*$/m.exec(fs.readFileSync(file, 'utf8'));
  return m ? m[1] : null;
}

const [cmd = 'status', arg] = process.argv.slice(2);
const en = path.join(CONTENT, 'en');

if (cmd === 'stamp') {
  if (!arg) throw new Error('usage: node scripts/i18n.mjs stamp <slug> [locale]');
  const locale = process.argv[4] ?? 'es';
  const src = path.join(en, `${arg}.mdx`);
  const dst = path.join(CONTENT, locale, `${arg}.mdx`);
  if (!fs.existsSync(dst)) throw new Error(`no translation at ${dst}`);
  const text = fs.readFileSync(dst, 'utf8');
  const hash = sha1(src);
  const next = /^sourceHash:.*$/m.test(text)
    ? text.replace(/^sourceHash:.*$/m, `sourceHash: "${hash}"`)
    : text.replace(/^---\r?\n/, `---\nsourceHash: "${hash}"\n`);
  fs.writeFileSync(dst, next);
  console.log(`stamped ${locale}/${arg}.mdx with ${hash}`);
} else {
  let bad = 0;
  for (const locale of TARGETS) {
    const missing = [];
    const stale = [];
    let ok = 0;
    for (const file of walk(en)) {
      const slug = slugOf(en, file);
      const t = path.join(CONTENT, locale, `${slug}.mdx`);
      if (!fs.existsSync(t)) missing.push(slug);
      else if (readHash(t) !== sha1(file)) stale.push(slug);
      else ok += 1;
    }
    bad += missing.length + stale.length;
    console.log(`[${locale}] ${ok} up to date, ${stale.length} stale, ${missing.length} missing`);
    for (const s of stale) console.log(`  stale    ${s}`);
    for (const s of missing) console.log(`  missing  ${s}`);
  }
  if (process.argv.includes('--strict') && bad) process.exit(1);
}
