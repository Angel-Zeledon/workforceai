import type { Metadata } from 'next';

import { homeCopy } from './home-copy';
import { OG_LOCALE, localePrefix, type Locale } from './i18n';
import { SITE_URL } from './site-url';

/** Landing metadata: canonical, hreflang alternates and per-locale Open Graph. */
export function homeMetadata(locale: Locale): Metadata {
  const c = homeCopy(locale).meta;
  const path = `${localePrefix(locale)}/`;
  return {
    title: { absolute: c.title },
    description: c.description,
    alternates: {
      canonical: path,
      languages: { en: '/', es: '/es/', 'x-default': '/' },
    },
    openGraph: {
      type: 'website',
      locale: OG_LOCALE[locale],
      url: `${SITE_URL}${path}`,
      siteName: 'Mymlflow',
      title: c.title,
      description: c.ogDescription,
    },
    twitter: { card: 'summary_large_image', title: c.title, description: c.ogDescription },
  };
}
