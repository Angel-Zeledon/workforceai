/**
 * Training-course loader (build time only: reads the filesystem).
 *
 *   content/courses/index.json                               catalog order
 *   content/courses/<id>/course.json                         metadata, modules, steps
 *   content/courses/<id>/<locale>/<module>/<step>.mdx        one file per step and locale
 *
 * English is the source. A Spanish step without a translation renders the
 * English file with a notice (and is not indexed), like the theory lessons.
 * The exam (questions, rules) lives only on the server; see
 * docs/superpowers/specs/2026-11-22-academy-design.md section 7.
 */
import fs from 'node:fs';
import path from 'node:path';

import matter from 'gray-matter';

import courseIndex from '@/content/courses/index.json';
import { courseHref, stepHref, type CourseModuleView, type CourseView, type StepKind, type StepRef } from '@/lib/course-links';
import { DEFAULT_LOCALE, type Locale } from '@/lib/i18n';
import { PRODUCTS, type Product } from '@/lib/urls';

const ROOT = path.join(process.cwd(), 'content', 'courses');

/** Static route segments under /courses/ that a course id must not shadow. */
const RESERVED_IDS = new Set(['signin', 'certificates', 'exam']);

type Localized<T> = Record<Locale, T>;

export interface CourseModuleDef {
  id: string;
  title: Localized<string>;
  description: Localized<string>;
  steps: string[];
}

export interface CourseDef {
  id: string;
  /** Which product the course teaches: mymlflow Office or mymlflow Labs. */
  product: Product;
  level: string;
  hours: number;
  title: Localized<string>;
  summary: Localized<string>;
  outcomes: Localized<string[]>;
  modules: CourseModuleDef[];
}

export interface StepFrontmatter {
  title: string;
  description: string;
  kind: StepKind;
  minutes: number;
  /** Labs: `section` (resolved by the app). Office: `product: office` and `path` (a screen of mymlflow Office). */
  app?: { product: Product; section?: string; path?: string; demo: boolean };
  /** Theory lesson slugs (`module/lesson`). */
  theory: string[];
  /** Product docs slugs on mymlflow.com. */
  docs: string[];
  checkpoint?: string;
  /** Spanish files only: hash of the English source they were translated from. */
  sourceHash?: string;
}

export interface CourseStep {
  course: string;
  module: string;
  step: string;
  /** `module/step`. */
  key: string;
  /** Locale of the file actually rendered. */
  locale: Locale;
  fallback: boolean;
  frontmatter: StepFrontmatter;
  body: string;
}

export const COURSE_IDS: string[] = (courseIndex as string[]).map(String);

const defCache = new Map<string, CourseDef | null>();

export function getCourseDef(id: string): CourseDef | null {
  if (defCache.has(id)) return defCache.get(id) ?? null;
  const file = path.join(ROOT, id, 'course.json');
  if (!COURSE_IDS.includes(id) || !fs.existsSync(file)) {
    defCache.set(id, null);
    return null;
  }
  if (RESERVED_IDS.has(id)) throw new Error(`course id "${id}" is reserved by a static route under /courses/`);
  const def = JSON.parse(fs.readFileSync(file, 'utf8')) as CourseDef;
  if (!PRODUCTS.includes(def.product)) throw new Error(`content/courses/${id}/course.json needs "product": "office" | "labs"`);
  if (def.id !== id) throw new Error(`content/courses/${id}/course.json has id "${def.id}"`);
  for (const m of def.modules) {
    if (m.id === 'exam') throw new Error(`course "${id}": module id "exam" is reserved by /courses/<course>/exam/`);
  }
  defCache.set(id, def);
  return def;
}

function stepFile(locale: Locale, course: string, key: string): string {
  return path.join(ROOT, course, locale, `${key}.mdx`);
}

function asStrings(v: unknown): string[] {
  return Array.isArray(v) ? v.map(String) : [];
}

const stepCache = new Map<string, CourseStep | null>();

function readStep(locale: Locale, course: string, key: string): CourseStep | null {
  const cacheKey = `${locale}:${course}:${key}`;
  if (stepCache.has(cacheKey)) return stepCache.get(cacheKey) ?? null;
  const file = stepFile(locale, course, key);
  if (!fs.existsSync(file)) {
    stepCache.set(cacheKey, null);
    return null;
  }
  const parsed = matter(fs.readFileSync(file, 'utf8'));
  const fm = parsed.data as Record<string, unknown>;
  const [module, step] = key.split('/');
  const app = fm.app as { product?: unknown; section?: unknown; path?: unknown; demo?: unknown } | undefined;
  const appProduct: Product = app?.product === 'office' ? 'office' : 'labs';
  const out: CourseStep = {
    course,
    module,
    step,
    key,
    locale,
    fallback: false,
    frontmatter: {
      title: String(fm.title ?? step),
      description: String(fm.description ?? ''),
      kind: fm.kind === 'app' ? 'app' : 'concept',
      minutes: Number(fm.minutes ?? 0),
      app:
        app && (app.section || app.path)
          ? {
              product: appProduct,
              section: app.section ? String(app.section) : undefined,
              path: app.path ? String(app.path) : undefined,
              demo: app.demo === true,
            }
          : undefined,
      theory: asStrings(fm.theory),
      docs: asStrings(fm.docs),
      checkpoint: fm.checkpoint ? String(fm.checkpoint) : undefined,
      sourceHash: fm.sourceHash ? String(fm.sourceHash) : undefined,
    },
    body: parsed.content,
  };
  stepCache.set(cacheKey, out);
  return out;
}

export function getStep(locale: Locale, course: string, key: string): CourseStep | null {
  const own = readStep(locale, course, key);
  if (own) return own;
  const en = readStep(DEFAULT_LOCALE, course, key);
  return en ? { ...en, fallback: locale !== DEFAULT_LOCALE } : null;
}

export function hasStepTranslation(locale: Locale, course: string, key: string): boolean {
  return readStep(locale, course, key) !== null;
}

/** `module/step` keys of a course in course order. */
export function courseStepKeys(course: string): string[] {
  const def = getCourseDef(course);
  return def ? def.modules.flatMap((m) => m.steps.map((s) => `${m.id}/${s}`)) : [];
}

export function courseStaticParams(): { course: string }[] {
  return COURSE_IDS.filter((id) => getCourseDef(id)).map((course) => ({ course }));
}

/** Every step route. Throws when a step listed in course.json has no English file. */
export function allCourseStepParams(): { course: string; module: string; step: string }[] {
  const out: { course: string; module: string; step: string }[] = [];
  for (const course of COURSE_IDS) {
    if (!getCourseDef(course)) throw new Error(`course "${course}" in content/courses/index.json has no course.json`);
    for (const key of courseStepKeys(course)) {
      const file = stepFile(DEFAULT_LOCALE, course, key);
      if (!fs.existsSync(file)) throw new Error(`course step "${course}/${key}" has no file at ${file}`);
      const [module, step] = key.split('/');
      out.push({ course, module, step });
    }
  }
  return out;
}

function stepRef(locale: Locale, course: string, key: string): StepRef {
  const s = getStep(locale, course, key);
  const [module, step] = key.split('/');
  return {
    key,
    module,
    step,
    href: stepHref(locale, course, key),
    title: s?.frontmatter.title ?? step,
    description: s?.frontmatter.description ?? '',
    kind: s?.frontmatter.kind ?? 'concept',
    minutes: s?.frontmatter.minutes ?? 0,
  };
}

export function getCourseView(locale: Locale, id: string): CourseView | null {
  const def = getCourseDef(id);
  if (!def) return null;
  const modules: CourseModuleView[] = def.modules.map((m, i) => ({
    id: m.id,
    index: i + 1,
    title: m.title[locale] ?? m.title.en,
    description: m.description[locale] ?? m.description.en,
    steps: m.steps.map((s) => stepRef(locale, id, `${m.id}/${s}`)),
  }));
  return {
    id,
    product: def.product,
    href: courseHref(locale, id),
    title: def.title[locale] ?? def.title.en,
    summary: def.summary[locale] ?? def.summary.en,
    outcomes: def.outcomes[locale] ?? def.outcomes.en ?? [],
    level: def.level,
    hours: def.hours,
    modules,
    stepCount: modules.reduce((n, m) => n + m.steps.length, 0),
  };
}

export function getCourseViews(locale: Locale, product?: Product): CourseView[] {
  return COURSE_IDS.map((id) => getCourseView(locale, id)).filter((c): c is CourseView => c !== null && (!product || c.product === product));
}

/** Ids of the Office courses (the header uses them to know which product a course page belongs to). */
export function officeCourseIds(): string[] {
  return COURSE_IDS.filter((id) => getCourseDef(id)?.product === 'office');
}

export interface StepPosition {
  module: CourseModuleView;
  /** 1-based index of the step in its module. */
  index: number;
  prev?: StepRef;
  next?: StepRef;
  isLast: boolean;
}

export function stepPosition(course: CourseView, key: string): StepPosition | null {
  const flat = course.modules.flatMap((m) => m.steps);
  const i = flat.findIndex((s) => s.key === key);
  if (i < 0) return null;
  const mod = course.modules.find((m) => m.id === flat[i].module);
  if (!mod) return null;
  return {
    module: mod,
    index: mod.steps.findIndex((s) => s.key === key) + 1,
    prev: i > 0 ? flat[i - 1] : undefined,
    next: i < flat.length - 1 ? flat[i + 1] : undefined,
    isLast: i === flat.length - 1,
  };
}
