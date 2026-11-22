/**
 * Cross-site link catalogs, generated from the MDX frontmatter of both sites:
 *
 *   apps/site/lib/learn-catalog.json   lesson slug -> { module, title: {en, es?} }
 *   apps/learn/lib/docs-catalog.json   docs slug   -> { title: {en, es?} }
 *
 * and a check that every `lessons:` entry in a docs page and every `docs:` /
 * `prerequisites:` entry in a lesson points at a page that exists.
 * Run from apps/learn: `npm run catalogs` (exit 1 on a broken link).
 */
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import matter from 'gray-matter';

const LEARN = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const SITE = path.resolve(LEARN, '..', 'site');

function walk(dir) {
  if (!fs.existsSync(dir)) return [];
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    const p = path.join(dir, e.name);
    return e.isDirectory() ? walk(p) : e.name.endsWith('.mdx') ? [p] : [];
  });
}

function collect(root) {
  const out = {};
  for (const locale of ['en', 'es']) {
    const base = path.join(root, locale);
    for (const file of walk(base)) {
      const slug = path.relative(base, file).replace(/\\/g, '/').replace(/\.mdx$/, '').replace(/^index$/, '');
      const fm = matter(fs.readFileSync(file, 'utf8')).data;
      out[slug] ??= { title: {}, fm: {} };
      out[slug].title[locale] = String(fm.title ?? slug);
      out[slug].fm[locale] = fm;
    }
  }
  return out;
}

const docs = collect(path.join(SITE, 'content', 'docs'));
const lessons = collect(path.join(LEARN, 'content', 'lessons'));
const problems = [];

for (const [slug, d] of Object.entries(docs)) {
  for (const l of d.fm.en?.lessons ?? []) if (!lessons[l]) problems.push(`docs ${slug || '(index)'}: unknown lesson "${l}"`);
}
for (const [slug, l] of Object.entries(lessons)) {
  for (const d of l.fm.en?.docs ?? []) if (!(d in docs)) problems.push(`lesson ${slug}: unknown docs page "${d}"`);
  for (const p of l.fm.en?.prerequisites ?? []) if (!lessons[p]) problems.push(`lesson ${slug}: unknown prerequisite "${p}"`);
}

const learnCatalog = Object.fromEntries(
  Object.entries(lessons)
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([slug, l]) => [slug, { module: slug.split('/')[0], title: l.title }]),
);
const docsCatalog = Object.fromEntries(
  Object.entries(docs)
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([slug, d]) => [slug, { title: d.title }]),
);

if (fs.existsSync(path.join(SITE, 'lib'))) {
  fs.writeFileSync(path.join(SITE, 'lib', 'learn-catalog.json'), `${JSON.stringify(learnCatalog, null, 2)}\n`);
}
fs.writeFileSync(path.join(LEARN, 'lib', 'docs-catalog.json'), `${JSON.stringify(docsCatalog, null, 2)}\n`);

console.log(`[catalogs] ${Object.keys(lessons).length} lessons, ${Object.keys(docs).length} docs pages`);
if (problems.length) {
  console.error(problems.map((p) => `  broken link: ${p}`).join('\n'));
  process.exit(1);
}
