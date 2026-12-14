import type { Metadata } from 'next';

import { labsCopy } from './labs-copy';
import { OG_LOCALE, localePrefix, type Locale } from './i18n';
import { SITE_URL } from './site-url';

/** mymlflow Labs page metadata: canonical, hreflang alternates and per-locale Open Graph. */
export function labsMetadata(locale: Locale): Metadata {
  const c = labsCopy(locale).meta;
  const path = `${localePrefix(locale)}/labs/`;
  return {
    title: { absolute: c.title },
    description: c.description,
    alternates: {
      canonical: path,
      languages: { en: '/labs/', es: '/es/labs/', 'x-default': '/labs/' },
    },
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
