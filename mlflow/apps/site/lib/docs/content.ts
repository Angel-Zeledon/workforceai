/**
 * Docs content loader (build time only: reads the filesystem).
 *
 *   content/docs/en/<slug>.mdx   English source (every nav entry must exist)
 *   content/docs/es/<slug>.mdx   Spanish translation, same slug and keys
 *
 * The root page is `index.mdx`. A Spanish route without a translation renders
 * the English file with a notice (and is not indexed), so `/es/docs` always
 * has the full navigation.
 */
import fs from 'node:fs';
import path from 'node:path';

import GithubSlugger from 'github-slugger';
import matter from 'gray-matter';

import { DEFAULT_LOCALE, localePrefix, type Locale } from '@/lib/i18n';
import { DOCS_NAV, productOfSlug, type DocsProduct } from '@/lib/docs/nav';

const ROOT = path.join(process.cwd(), 'content', 'docs');

export type DocStatus = 'stub' | 'draft' | 'complete';

export interface DocFrontmatter {
  title: string;
  description: string;
  status: DocStatus;
  updated?: string;
  /** Learning-site lesson slugs (`module/lesson`) shown as "Learn the theory". */
  lessons: string[];
  /** Spanish files only: hash of the English source they were translated from. */
  sourceHash?: string;
}

export interface Doc {
  slug: string;
  /** Locale of the file actually rendered. */
  locale: Locale;
  /** True when the requested locale had no file and English is shown. */
  fallback: boolean;
  frontmatter: DocFrontmatter;
  body: string;
}

export interface Heading {
  depth: 2 | 3;
  text: string;
  id: string;
}

export interface NavItem {
  slug: string;
  href: string;
  title: string;
}

export interface NavSection {
  id: string;
  product: DocsProduct;
  title: string;
  items: NavItem[];
}

function filePath(locale: Locale, slug: string): string {
  return path.join(ROOT, locale, `${slug || 'index'}.mdx`);
}

const cache = new Map<string, Doc | null>();

function read(locale: Locale, slug: string): Doc | null {
  const key = `${locale}:${slug}`;
  if (cache.has(key)) return cache.get(key) ?? null;
  const file = filePath(locale, slug);
  if (!fs.existsSync(file)) {
    cache.set(key, null);
    return null;
  }
  const parsed = matter(fs.readFileSync(file, 'utf8'));
  const fm = parsed.data as Partial<DocFrontmatter>;
  const doc: Doc = {
    slug,
    locale,
    fallback: false,
    frontmatter: {
      title: String(fm.title ?? slug),
      description: String(fm.description ?? ''),
      status: (fm.status as DocStatus) ?? 'stub',
      updated: fm.updated ? String(fm.updated) : undefined,
      lessons: Array.isArray(fm.lessons) ? fm.lessons.map(String) : [],
      sourceHash: fm.sourceHash ? String(fm.sourceHash) : undefined,
    },
    body: parsed.content,
  };
  cache.set(key, doc);
  return doc;
}

/** The doc for a locale, falling back to English. */
export function getDoc(locale: Locale, slug: string): Doc | null {
  const own = read(locale, slug);
  if (own) return own;
  const en = read(DEFAULT_LOCALE, slug);
  return en ? { ...en, fallback: locale !== DEFAULT_LOCALE } : null;
}

/** True when a real file exists for this locale (used for hreflang). */
export function hasTranslation(locale: Locale, slug: string): boolean {
  return read(locale, slug) !== null;
}

/** Every slug in navigation order. Throws if a nav entry has no English file. */
export function allSlugs(): string[] {
  const slugs = DOCS_NAV.flatMap((s) => s.items);
  for (const slug of slugs) {
    if (!fs.existsSync(filePath(DEFAULT_LOCALE, slug))) {
      throw new Error(`docs nav entry "${slug}" has no file at ${filePath(DEFAULT_LOCALE, slug)}`);
    }
  }
  return slugs;
}

export function docHref(locale: Locale, slug: string): string {
  return `${localePrefix(locale)}/docs/${slug ? `${slug}/` : ''}`;
}

/** Navigation sections, optionally only those of one product (Labs or Office). */
export function getNav(locale: Locale, product?: DocsProduct): NavSection[] {
  return DOCS_NAV.filter((section) => !product || section.product === product).map((section) => ({
    id: section.id,
    product: section.product,
    title: section.title[locale] ?? section.title.en,
    items: section.items.map((slug) => ({
      slug,
      href: docHref(locale, slug),
      title: getDoc(locale, slug)?.frontmatter.title ?? slug,
    })),
  }));
}

export function sectionOf(slug: string): (typeof DOCS_NAV)[number] | undefined {
  return DOCS_NAV.find((s) => s.items.includes(slug));
}

export function prevNext(locale: Locale, slug: string): { prev?: NavItem; next?: NavItem } {
  const flat = getNav(locale, productOfSlug(slug)).flatMap((s) => s.items);
  const i = flat.findIndex((x) => x.slug === slug);
  return { prev: i > 0 ? flat[i - 1] : undefined, next: i >= 0 && i < flat.length - 1 ? flat[i + 1] : undefined };
}

/** Plain text of a markdown heading, as rehype-slug sees it (hast toString). */
function headingText(raw: string): string {
  return raw
    .replace(/\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/<[^>]+>/g, '')
    .replace(/[`*_]/g, '')
    .replace(/\\(.)/g, '$1')
    .trim();
}

/**
 * `##` and `###` headings with the ids rehype-slug will assign. All heading
 * levels go through one slugger in document order, exactly like rehype-slug,
 * so duplicate titles get the same `-1` suffixes.
 */
export function getHeadings(body: string): Heading[] {
  const slugger = new GithubSlugger();
  const out: Heading[] = [];
  let fence: string | null = null;
  for (const line of body.split(/\r?\n/)) {
    const f = /^\s*(```+|~~~+)/.exec(line);
    if (f) {
      if (fence === null) fence = f[1];
      else if (line.trim().startsWith(fence)) fence = null;
      continue;
    }
    if (fence !== null) continue;
    const m = /^(#{1,6})\s+(.+?)\s*#*\s*$/.exec(line);
    if (!m) continue;
    const text = headingText(m[2]);
    const id = slugger.slug(text);
    const depth = m[1].length;
    if (depth === 2 || depth === 3) out.push({ depth, text, id });
  }
  return out;
}

/** Searchable plain text: no code fences, JSX tags, comments or markdown marks. */
export function plainText(body: string, max = 4000): string {
  return body
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/\{\/\*[\s\S]*?\*\/\}/g, ' ')
    .replace(/<[^>]+>/g, ' ')
    .replace(/\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/[#>*_`|]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
    .slice(0, max);
}
