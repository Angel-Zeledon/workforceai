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
  openOffice: 'Open mymlflow Office',
  openLabs: 'Open mymlflow Labs',
  productOffice: 'Office',
  productLabs: 'Labs',
  productOfficeFull: 'mymlflow Office',
  productLabsFull: 'mymlflow Labs',
  chooseArea: 'Choose your area',
  homeTitle: 'Learn mymlflow',
  homeBody:
    'mymlflow Office is the complete product: one office that gives AI to every department of a company. Learn it here, from your first request to management. Labs is the extension for data teams that need advanced ML.',
  homeMetaTitle: 'Learn mymlflow: Office and Labs',
  officeTagline: 'AI agents for companies with departments',
  officeBlurb:
    'Learn to use mymlflow Office: one chat for every request, department agents, approvals, traces, files, budgets and the views for team leaders and management.',
  officeFor: 'For employees, department leaders and management',
  labsTagline: 'Machine learning and data platform',
  labsBlurb:
    'Learn machine learning and the data craft on mymlflow Labs: courses by profession (data engineer, data scientist, data analyst), the theory curriculum and the certification exam.',
  labsFor: 'For data engineers, data scientists and data analysts',
  officeTitle: 'mymlflow Office: courses',
  officeLead:
    'Learn to work with AI agents in a company with departments: from your first request to approvals, traces, budgets and the views for leaders and management.',
  officeMetaDescription:
    'Free courses for mymlflow Office, the AI agents platform for companies with departments: the chat, department agents, approvals, files, budgets and management views.',
  officeNoCertificate: 'These courses have no exam: each step ends with a checkpoint so you can confirm what you learned.',
  labsTitle: 'mymlflow Labs: courses and theory',
  labsLead: 'Machine learning and the data craft: courses by profession, the theory curriculum and the certification exam.',
  labsCoursesTitle: 'Labs courses',
  labsTheoryTitle: 'Theory curriculum',
  officeCoursesTitle: 'Office courses',
  seeAllCourses: 'See all courses',
  labsUpsellTitle: 'Does your data team need advanced ML?',
  labsUpsellBody: 'mymlflow Labs is the extension for data and ML teams: everything they need to build, track and deploy models.',
  labsComplement: 'Labs is the complement of Office for data and ML teams. Start with',
  coursesCount: '{n} courses',
  officeSee: 'See the Office courses',
  labsSee: 'See the Labs courses and theory',
  certificationNote: 'The mymlflow Labs certification exam: open to anyone, with a certificate you can verify.',
  labsMetaDescription:
    'Machine learning and data courses for mymlflow Labs: courses by profession, the free theory curriculum and the certification exam with a verifiable certificate.',
  allCoursesLead: 'Courses for both products. Office courses teach agents in a company; Labs courses teach the data platform.',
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
  openOffice: 'Abrir mymlflow Oficinas',
  openLabs: 'Abrir mymlflow Laboratorio',
  productOffice: 'Oficinas',
  productLabs: 'Laboratorio',
  productOfficeFull: 'mymlflow Oficinas',
  productLabsFull: 'mymlflow Laboratorio',
  chooseArea: 'Elige tu área',
  homeTitle: 'Aprende mymlflow',
  homeBody:
    'mymlflow Oficinas es el producto completo: una oficina que da IA a cada departamento de una empresa. Aprende aquí desde tu primer pedido hasta la dirección. Laboratorio es la ampliación para equipos de datos que necesitan ML avanzado.',
  homeMetaTitle: 'Aprende mymlflow: Oficinas y Laboratorio',
  officeTagline: 'Agentes de IA para empresas con departamentos',
  officeBlurb:
    'Aprende a usar mymlflow Oficinas: un chat para cada pedido, agentes por departamento, aprobaciones, trazas, archivos, presupuestos y las vistas para líderes de equipo y dirección.',
  officeFor: 'Para empleados, líderes de departamento y dirección',
  labsTagline: 'Plataforma de machine learning y datos',
  labsBlurb:
    'Aprende machine learning y el oficio de los datos en mymlflow Laboratorio: cursos por profesión (ingeniería de datos, ciencia de datos, análisis de datos), el temario de teoría y el examen de certificación.',
  labsFor: 'Para ingenieros de datos, científicos de datos y analistas',
  officeTitle: 'mymlflow Oficinas: cursos',
  officeLead:
    'Aprende a trabajar con agentes de IA en una empresa con departamentos: desde tu primer pedido hasta aprobaciones, trazas, presupuestos y las vistas de líderes y dirección.',
  officeMetaDescription:
    'Cursos gratuitos de mymlflow Oficinas, la plataforma de agentes de IA para empresas con departamentos: el chat, los agentes por departamento, aprobaciones, archivos, presupuestos y vistas de dirección.',
  officeNoCertificate: 'Estos cursos no tienen examen: cada paso termina con un punto de control para que confirmes lo aprendido.',
  labsTitle: 'mymlflow Laboratorio: cursos y teoría',
  labsLead: 'Machine learning y el oficio de los datos: cursos por profesión, el temario de teoría y el examen de certificación.',
  labsCoursesTitle: 'Cursos de Laboratorio',
  labsTheoryTitle: 'Temario de teoría',
  officeCoursesTitle: 'Cursos de Oficinas',
  seeAllCourses: 'Ver todos los cursos',
  labsUpsellTitle: '¿Tu equipo de datos necesita ML avanzado?',
  labsUpsellBody: 'mymlflow Laboratorio es la ampliación para equipos de datos y ML: todo lo que necesitan para crear, seguir y desplegar modelos.',
  labsComplement: 'Laboratorio es el complemento de Oficinas para equipos de datos y ML. Empieza por',
  coursesCount: '{n} cursos',
  officeSee: 'Ver los cursos de Oficinas',
  labsSee: 'Ver los cursos y la teoría de Laboratorio',
  certificationNote: 'El examen de certificación de mymlflow Laboratorio: abierto a todos, con un certificado verificable.',
  labsMetaDescription:
    'Cursos de machine learning y datos para mymlflow Laboratorio: cursos por profesión, el temario de teoría gratuito y el examen de certificación con certificado verificable.',
  allCoursesLead: 'Cursos de los dos productos. Los de Oficinas enseñan los agentes en la empresa; los de Laboratorio, la plataforma de datos.',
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
