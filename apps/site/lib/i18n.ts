/**
 * Locales for mymlflow.com. English is the source; Spanish lives under `/es`.
 *
 * Only the docs are translated (`/docs/...` and `/es/docs/...`); the landing
 * page is English. UI strings for shared chrome live in `DICT`; page content
 * lives in one MDX file per locale (content/docs/<locale>/<slug>.mdx).
 */
export const LOCALES = ['en', 'es'] as const;
export type Locale = (typeof LOCALES)[number];
export const DEFAULT_LOCALE: Locale = 'en';

export const LOCALE_NAMES: Record<Locale, string> = { en: 'English', es: 'Español' };
export const OG_LOCALE: Record<Locale, string> = { en: 'en_US', es: 'es_ES' };

export function isLocale(v: string): v is Locale {
  return (LOCALES as readonly string[]).includes(v);
}

/** `/es` for Spanish, empty for English. */
export function localePrefix(locale: Locale): string {
  return locale === DEFAULT_LOCALE ? '' : `/${locale}`;
}

/** Locale of a pathname (`/es/docs/x/` -> es). */
export function localeFromPath(pathname: string | null | undefined): Locale {
  const seg = (pathname ?? '/').split('/')[1] ?? '';
  return isLocale(seg) ? seg : DEFAULT_LOCALE;
}

/**
 * Localise a root-relative link written in an English MDX source. Only docs
 * links move (`/docs/x/` -> `/es/docs/x/`); the landing and assets stay.
 */
export function localizeHref(href: string, locale: Locale): string {
  if (locale === DEFAULT_LOCALE) return href;
  if (href === '/docs' || href.startsWith('/docs/') || href.startsWith('/docs#')) {
    return `${localePrefix(locale)}${href}`;
  }
  return href;
}

const en = {
  product: 'Product',
  features: 'Features',
  pricing: 'Pricing',
  faq: 'FAQ',
  docs: 'Docs',
  learn: 'Learn',
  signIn: 'Sign in',
  contactSales: 'Contact sales',
  contact: 'Contact',
  tagline: 'Machine learning, built visually.',
  terms: 'Terms',
  privacy: 'Privacy',
  cookies: 'Cookies',
  status: 'Service status',
  rights: 'All rights reserved.',
  language: 'Language',
  documentation: 'Documentation',
  searchDocs: 'Search docs',
  searchPlaceholder: 'Search the documentation',
  searchNoResults: 'No pages match',
  searchHint: 'Type to search titles, headings and text.',
  close: 'Close',
  menu: 'Menu',
  onThisPage: 'On this page',
  previous: 'Previous',
  next: 'Next',
  notTranslated: 'This page is not available in your language yet. You are reading the English version.',
  stub: 'This page is being written. The outline below shows what it will cover.',
  learnTheory: 'Learn the theory',
  learnTheoryHint: 'Lessons on learning.mymlflow.com that explain the ideas behind this page.',
  updated: 'Updated',
  copy: 'Copy',
  copied: 'Copied',
  backToDocs: 'Docs home',
};

export type Dict = typeof en;

const es: Dict = {
  product: 'Producto',
  features: 'Funciones',
  pricing: 'Precios',
  faq: 'Preguntas',
  docs: 'Documentación',
  learn: 'Aprende',
  signIn: 'Iniciar sesión',
  contactSales: 'Contactar ventas',
  contact: 'Contacto',
  tagline: 'Machine learning, construido visualmente.',
  terms: 'Términos',
  privacy: 'Privacidad',
  cookies: 'Cookies',
  status: 'Estado del servicio',
  rights: 'Todos los derechos reservados.',
  language: 'Idioma',
  documentation: 'Documentación',
  searchDocs: 'Buscar',
  searchPlaceholder: 'Buscar en la documentación',
  searchNoResults: 'Ninguna página coincide con',
  searchHint: 'Escribe para buscar en títulos, encabezados y texto.',
  close: 'Cerrar',
  menu: 'Menú',
  onThisPage: 'En esta página',
  previous: 'Anterior',
  next: 'Siguiente',
  notTranslated: 'Esta página aún no está traducida. Estás leyendo la versión en inglés.',
  stub: 'Esta página está en redacción. El esquema muestra lo que cubrirá.',
  learnTheory: 'Aprende la teoría',
  learnTheoryHint: 'Lecciones en learning.mymlflow.com que explican las ideas detrás de esta página.',
  updated: 'Actualizado',
  copy: 'Copiar',
  copied: 'Copiado',
  backToDocs: 'Inicio de la documentación',
};

export const DICT: Record<Locale, Dict> = { en, es };

export function t(locale: Locale): Dict {
  return DICT[locale] ?? en;
}
