/**
 * Course routes and the plain view types the course pages hand to client
 * components. No filesystem access here, so client code can import it
 * (lib/courses.ts is the build-time loader).
 */
import courseIndex from '@/content/courses/index.json';
import { localePrefix, type Locale } from '@/lib/i18n';

/** The course whose exam is THE certification (first of the catalog). */
export const CERTIFICATION_COURSE: string = courseIndex[0];

/**
 * The certification exam as the pages announce it before the API answers.
 * Twin of `exam` in services/api/pycaret_server/academy/courses/foundations/course.yaml;
 * services/api/tests/test_academy_site.py fails when they drift.
 */
export const EXAM_FACTS = { questions: 30, minutes: 60, needed: 24, hours: 24 } as const;

export type { Product } from '@/lib/urls';

export type StepKind = 'app' | 'concept';

export interface StepRef {
  /** `module/step`, the id the progress API uses. */
  key: string;
  module: string;
  step: string;
  href: string;
  title: string;
  description: string;
  kind: StepKind;
  minutes: number;
}

export interface CourseModuleView {
  id: string;
  /** 1-based position in the course. */
  index: number;
  title: string;
  description: string;
  steps: StepRef[];
}

export interface CourseView {
  id: string;
  product: 'office' | 'labs';
  href: string;
  title: string;
  summary: string;
  outcomes: string[];
  level: string;
  hours: number;
  modules: CourseModuleView[];
  stepCount: number;
}

/** Product landing pages: /office, /labs (en) and /es/office, /es/labs. */
export function productHref(locale: Locale, product: 'office' | 'labs'): string {
  return `${localePrefix(locale)}/${product}/`;
}

export function catalogHref(locale: Locale): string {
  return `${localePrefix(locale)}/courses/`;
}

export function courseHref(locale: Locale, course: string): string {
  return `${localePrefix(locale)}/courses/${course}/`;
}

export function stepHref(locale: Locale, course: string, key: string): string {
  return `${localePrefix(locale)}/courses/${course}/${key}/`;
}

/** The certification exam: /training/exam/ (en), /capacitacion/examen/ (es). */
export function certificationHref(locale: Locale): string {
  return locale === 'es' ? '/capacitacion/examen/' : '/training/exam/';
}

export function examHref(locale: Locale, course: string): string {
  if (course === CERTIFICATION_COURSE) return certificationHref(locale);
  return `${localePrefix(locale)}/courses/${course}/exam/`;
}

export function signinHref(locale: Locale): string {
  return `${localePrefix(locale)}/courses/signin/`;
}

export function certificatesHref(locale: Locale): string {
  return `${localePrefix(locale)}/courses/certificates/`;
}

export function verifyHref(locale: Locale, code?: string): string {
  const base = locale === 'es' ? '/capacitacion/certificado' : '/training/certificate';
  return `${base}/${code ? `${encodeURIComponent(code)}/` : ''}`;
}

/** Theory lesson route (same as lib/curriculum.ts, without the filesystem import). */
export function lessonHref(locale: Locale, slug: string): string {
  return `${localePrefix(locale)}/${slug}/`;
}
