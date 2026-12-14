/**
 * Curriculum loader (build time only: reads the filesystem).
 *
 *   content/curriculum.json                      module order + lesson order
 *   content/lessons/en/<module>/<lesson>.mdx     English source (must exist)
 *   content/lessons/es/<module>/<lesson>.mdx     Spanish, same slug and keys
 *
 * A Spanish route without a translation renders the English lesson with a
 * notice (and is not indexed), so `/es/` always has the full curriculum.
 */
import fs from 'node:fs';
import path from 'node:path';

import GithubSlugger from 'github-slugger';
import matter from 'gray-matter';

import curriculum from '@/content/curriculum.json';
import { DEFAULT_LOCALE, localePrefix, type Locale } from '@/lib/i18n';

const ROOT = path.join(process.cwd(), 'content', 'lessons');

export type LessonStatus = 'stub' | 'draft' | 'complete';
export type Level = 'beginner' | 'intermediate' | 'advanced';

export interface QuizQuestion {
  q: string;
  options: string[];
  /** Index (0-based) of the correct option. */
  answer: number;
  explain?: string;
}

export interface LessonFrontmatter {
  title: string;
  description: string;
  status: LessonStatus;
  updated?: string;
  level: Level;
  minutes: number;
  objectives: string[];
  /** Lesson slugs (`module/lesson`). */
  prerequisites: string[];
  /** Product docs slugs on mymlflow.com (for example `modeling/cross-validation`). */
  docs: string[];
  tryIt?: { section: string; label: string; steps: string[] };
  quiz: QuizQuestion[];
  /** Spanish files only: hash of the English source they were translated from. */
  sourceHash?: string;
}

export interface Lesson {
  slug: string;
  module: string;
  lesson: string;
  /** Locale of the file actually rendered. */
  locale: Locale;
  fallback: boolean;
  frontmatter: LessonFrontmatter;
  body: string;
}

interface ModuleDef {
  slug: string;
  title: Record<Locale, string>;
  description: Record<Locale, string>;
  lessons: string[];
}

export const MODULES: ModuleDef[] = (curriculum as { modules: ModuleDef[] }).modules;

function filePath(locale: Locale, slug: string): string {
  return path.join(ROOT, locale, `${slug}.mdx`);
}

const cache = new Map<string, Lesson | null>();

function asStrings(v: unknown): string[] {
  return Array.isArray(v) ? v.map(String) : [];
}

function read(locale: Locale, slug: string): Lesson | null {
  const key = `${locale}:${slug}`;
  if (cache.has(key)) return cache.get(key) ?? null;
  const file = filePath(locale, slug);
  if (!fs.existsSync(file)) {
    cache.set(key, null);
    return null;
  }
  const parsed = matter(fs.readFileSync(file, 'utf8'));
  const fm = parsed.data as Record<string, unknown>;
  const [module, lesson] = slug.split('/');
  const tryIt = fm.tryIt as { section?: unknown; label?: unknown; steps?: unknown } | undefined;
  const out: Lesson = {
    slug,
    module,
    lesson,
    locale,
    fallback: false,
    frontmatter: {
      title: String(fm.title ?? slug),
      description: String(fm.description ?? ''),
      status: (fm.status as LessonStatus) ?? 'stub',
      updated: fm.updated ? String(fm.updated) : undefined,
      level: (fm.level as Level) ?? 'beginner',
      minutes: Number(fm.minutes ?? 10),
      objectives: asStrings(fm.objectives),
      prerequisites: asStrings(fm.prerequisites),
      docs: asStrings(fm.docs),
      tryIt: tryIt
        ? { section: String(tryIt.section ?? 'overview'), label: String(tryIt.label ?? ''), steps: asStrings(tryIt.steps) }
        : undefined,
      quiz: Array.isArray(fm.quiz) ? (fm.quiz as QuizQuestion[]) : [],
      sourceHash: fm.sourceHash ? String(fm.sourceHash) : undefined,
    },
    body: parsed.content,
  };
  cache.set(key, out);
  return out;
}

export function getLesson(locale: Locale, slug: string): Lesson | null {
  const own = read(locale, slug);
  if (own) return own;
  const en = read(DEFAULT_LOCALE, slug);
  return en ? { ...en, fallback: locale !== DEFAULT_LOCALE } : null;
}

export function hasTranslation(locale: Locale, slug: string): boolean {
  return read(locale, slug) !== null;
}

/** Every lesson slug in curriculum order. Throws when a lesson has no English file. */
export function allLessonSlugs(): string[] {
  const slugs = MODULES.flatMap((m) => m.lessons.map((l) => `${m.slug}/${l}`));
  for (const s of slugs) {
    if (!fs.existsSync(filePath(DEFAULT_LOCALE, s))) {
      throw new Error(`curriculum lesson "${s}" has no file at ${filePath(DEFAULT_LOCALE, s)}`);
    }
  }
  return slugs;
}

export function lessonHref(locale: Locale, slug: string): string {
  return `${localePrefix(locale)}/${slug}/`;
}

export function moduleHref(locale: Locale, module: string): string {
  return `${localePrefix(locale)}/${module}/`;
}

/** Labs landing: the theory curriculum and the Labs courses. */
export function labsHref(locale: Locale): string {
  return `${localePrefix(locale)}/labs/`;
}

export function homeHref(locale: Locale): string {
  return `${localePrefix(locale)}/`;
}

export interface LessonRef {
  slug: string;
  href: string;
  title: string;
  minutes: number;
  status: LessonStatus;
}

export interface ModuleView {
  slug: string;
  href: string;
  title: string;
  description: string;
  lessons: LessonRef[];
}

export function getModules(locale: Locale): ModuleView[] {
  return MODULES.map((m) => ({
    slug: m.slug,
    href: moduleHref(locale, m.slug),
    title: m.title[locale] ?? m.title.en,
    description: m.description[locale] ?? m.description.en,
    lessons: m.lessons.map((l) => {
      const slug = `${m.slug}/${l}`;
      const doc = getLesson(locale, slug);
      return {
        slug,
        href: lessonHref(locale, slug),
        title: doc?.frontmatter.title ?? slug,
        minutes: doc?.frontmatter.minutes ?? 10,
        status: doc?.frontmatter.status ?? 'stub',
      };
    }),
  }));
}

export function getModule(locale: Locale, module: string): ModuleView | undefined {
  return getModules(locale).find((m) => m.slug === module);
}

export function neighbours(
  locale: Locale,
  slug: string,
): { prev?: LessonRef; next?: LessonRef; index: number; total: number } {
  const flat = getModules(locale).flatMap((m) => m.lessons);
  const i = flat.findIndex((l) => l.slug === slug);
  return {
    prev: i > 0 ? flat[i - 1] : undefined,
    next: i >= 0 && i < flat.length - 1 ? flat[i + 1] : undefined,
    index: i + 1,
    total: flat.length,
  };
}

export interface Heading {
  depth: 2 | 3;
  text: string;
  id: string;
}

/** `##`/`###` headings with the ids rehype-slug assigns (same slugger, document order). */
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
    const text = m[2]
      .replace(/\[([^\]]*)\]\([^)]*\)/g, '$1')
      .replace(/<[^>]+>/g, '')
      .replace(/[`*_]/g, '')
      .trim();
    const id = slugger.slug(text);
    const depth = m[1].length;
    if (depth === 2 || depth === 3) out.push({ depth, text, id });
  }
  return out;
}
