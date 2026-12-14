import type { Metadata } from 'next';

import { OG_LOCALE, localePrefix, t, type Locale } from '@/lib/i18n';
import { PORTAL_URL } from '@/lib/urls';

export function metaFor(locale: Locale): Metadata {
  const s = t(locale);
  const path = `${localePrefix(locale)}/`;
  return {
    title: s.title,
    description: s.description,
    alternates: { canonical: `${PORTAL_URL}${path}`, languages: { en: `${PORTAL_URL}/`, es: `${PORTAL_URL}/es/` } },
    openGraph: { type: 'website', siteName: 'mymlflow', title: s.title, description: s.description, url: `${PORTAL_URL}${path}`, locale: OG_LOCALE[locale] },
    twitter: { card: 'summary_large_image', title: s.title, description: s.description },
  };
}
