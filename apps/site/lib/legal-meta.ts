import type { Metadata } from 'next';

import { getLegalDoc } from './legal';
import { localePrefix, OG_LOCALE, type Locale } from './i18n';
import { SITE_URL } from './site-url';

/** Metadata of /legal (slug undefined) and /legal/<slug>, with hreflang alternates. */
export function legalMetadata(locale: Locale, slug?: string): Metadata {
  const doc = slug ? getLegalDoc(slug) : undefined;
  const title = doc ? doc.title[locale] : locale === 'es' ? 'Legal' : 'Legal';
  const description = doc
    ? doc.description[locale]
    : locale === 'es'
      ? 'Términos, privacidad, cookies, aviso legal, encargo de tratamiento y uso de IA de mymlflow Oficinas y mymlflow Laboratorio.'
      : 'Terms, privacy, cookies, imprint, data processing addendum and AI use for mymlflow Office and mymlflow Labs.';
  const tail = slug ? `/legal/${slug}/` : '/legal/';
  return {
    title,
    description,
    alternates: {
      canonical: `${localePrefix(locale)}${tail}`,
      languages: { en: tail, es: `/es${tail}`, 'x-default': tail },
    },
    openGraph: { type: 'website', locale: OG_LOCALE[locale], url: `${SITE_URL}${localePrefix(locale)}${tail}`, siteName: 'mymlflow', title, description },
  };
}
