import type { Metadata } from 'next';

import { brandCopy } from './brand-copy';
import { OG_LOCALE, localePrefix, type Locale } from './i18n';
import { SITE_URL } from './site-url';

/** Home metadata: canonical, hreflang alternates and per-locale Open Graph. */
export function brandMetadata(locale: Locale): Metadata {
  const c = brandCopy(locale).meta;
  const path = `${localePrefix(locale)}/`;
  return {
    title: { absolute: c.title },
    description: c.description,
    alternates: { canonical: path, languages: { en: '/', es: '/es/', 'x-default': '/' } },
    openGraph: {
      type: 'website',
      locale: OG_LOCALE[locale],
      url: `${SITE_URL}${path}`,
      siteName: 'mymlflow',
      title: c.title,
      description: c.ogDescription,
    },
    twitter: { card: 'summary_large_image', title: c.title, description: c.ogDescription },
  };
}
