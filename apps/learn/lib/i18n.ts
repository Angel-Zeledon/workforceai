/**
 * Locales for learning.mymlflow.com. English is the source at `/`; Spanish
 * lives under `/es`. Lessons are one MDX file per locale with identical
 * slugs and frontmatter keys (content/lessons/<locale>/<module>/<lesson>.mdx).
 */
export const LOCALES = ['en', 'es'] as const;
export type Locale = (typeof LOCALES)[number];
export const DEFAULT_LOCALE: Locale = 'en';
export const OG_LOCALE: Record<Locale, string> = { en: 'en_US', es: 'es_ES' };

export function isLocale(v: string): v is Locale {
  return (LOCALES as readonly string[]).includes(v);
}

export function localePrefix(locale: Locale): string {
  return locale === DEFAULT_LOCALE ? '' : `/${locale}`;
}

export function localeFromPath(pathname: string | null | undefined): Locale {
  const seg = (pathname ?? '/').split('/')[1] ?? '';
  if (seg === 'capacitacion') return 'es'; // /capacitacion/examen, /capacitacion/certificado/<ID>
  return isLocale(seg) ? seg : DEFAULT_LOCALE;
}

/** Localise a root-relative link from an English lesson source. */
export function localizeHref(href: string, locale: Locale): string {
  if (locale === DEFAULT_LOCALE || !href.startsWith('/')) return href;
  if (href.startsWith(`/${locale}/`) || /\.[a-z0-9]+$/i.test(href.split(/[?#]/)[0])) return href;
  return `${localePrefix(locale)}${href}`;
}

const en = {
  learn: 'Learn',
  courses: 'Courses',
  certification: 'Certification',
  verifyCertificate: 'Verify a certificate',
  curriculum: 'Curriculum',
  docs: 'Docs',
  openApp: 'Open mymlflow',
  language: 'Language',
  heroTitle: 'Learn machine learning the way data scientists work',
  heroBody:
    'Short lessons on the ideas behind every model: data, features, algorithms, evaluation and production. Each one starts with intuition, shows the math, works an example and links to the screen in mymlflow where you can try it.',
  start: 'Start with the first lesson',
  continueLearning: 'Continue',
  lessons: 'lessons',
  lessonOf: 'Lesson {n} of {m}',
  minutes: '{n} min',
  level: { beginner: 'Beginner', intermediate: 'Intermediate', advanced: 'Advanced' } as Record<string, string>,
  youWillLearn: 'You will learn to',
  before: 'Before this lesson',
  tryIt: 'Try it in mymlflow',
  tryItOpen: 'Open in mymlflow',
  readDocs: 'Read in the docs',
  quiz: 'Check your understanding',
  check: 'Check answers',
  retry: 'Try again',
  correct: 'Correct',
  incorrect: 'Not quite',
  score: '{n} of {m} correct',
  markDone: 'Mark lesson as done',
  done: 'Lesson done',
  nextLesson: 'Next lesson',
  previousLesson: 'Previous lesson',
  allModules: 'All modules',
  menu: 'Lessons',
  close: 'Close',
  onThisPage: 'On this page',
  notTranslated: 'This lesson is not available in your language yet. You are reading the English version.',
  stub: 'This lesson is being written. The outline below shows what it will cover.',
  progress: '{n} of {m} done',
  module: 'Module',
  footerNote: 'Lessons by the team behind mymlflow.',
  copy: 'Copy',
  copied: 'Copied',
};

export type Dict = typeof en;

const es: Dict = {
  learn: 'Aprende',
  courses: 'Cursos',
  certification: 'Certificación',
  verifyCertificate: 'Verificar un certificado',
  curriculum: 'Temario',
  docs: 'Documentación',
  openApp: 'Abrir mymlflow',
  language: 'Idioma',
  heroTitle: 'Aprende machine learning como trabajan los científicos de datos',
  heroBody:
    'Lecciones breves sobre las ideas detrás de cada modelo: datos, variables, algoritmos, evaluación y producción. Cada una empieza por la intuición, muestra las matemáticas, resuelve un ejemplo y enlaza a la pantalla de mymlflow donde puedes practicarla.',
  start: 'Empieza por la primera lección',
  continueLearning: 'Continuar',
  lessons: 'lecciones',
  lessonOf: 'Lección {n} de {m}',
  minutes: '{n} min',
  level: { beginner: 'Inicial', intermediate: 'Intermedio', advanced: 'Avanzado' },
  youWillLearn: 'Aprenderás a',
  before: 'Antes de esta lección',
  tryIt: 'Pruébalo en mymlflow',
  tryItOpen: 'Abrir en mymlflow',
  readDocs: 'Leer en la documentación',
  quiz: 'Comprueba lo que sabes',
  check: 'Comprobar respuestas',
  retry: 'Intentar de nuevo',
  correct: 'Correcto',
  incorrect: 'No exactamente',
  score: '{n} de {m} correctas',
  markDone: 'Marcar lección como hecha',
  done: 'Lección hecha',
  nextLesson: 'Siguiente lección',
  previousLesson: 'Lección anterior',
  allModules: 'Todos los módulos',
  menu: 'Lecciones',
  close: 'Cerrar',
  onThisPage: 'En esta página',
  notTranslated: 'Esta lección aún no está traducida. Estás leyendo la versión en inglés.',
  stub: 'Esta lección está en redacción. El esquema muestra lo que cubrirá.',
  progress: '{n} de {m} hechas',
  module: 'Módulo',
  footerNote: 'Lecciones del equipo de mymlflow.',
  copy: 'Copiar',
  copied: 'Copiado',
};

export const DICT: Record<Locale, Dict> = { en, es };

export function t(locale: Locale): Dict {
  return DICT[locale] ?? en;
}

export function fmt(template: string, vars: Record<string, string | number>): string {
  return template.replace(/\{(\w+)\}/g, (_, k: string) => String(vars[k] ?? ''));
}
