/**
 * `/sitemap.xml` for the static export: the home, the two product pages plus every docs
 * page that is indexable (not a stub), in each locale that has a real
 * translation, with hreflang alternates.
 */
import type { MetadataRoute } from 'next';

import { allSlugs, docHref, getDoc, hasTranslation } from '@/lib/docs/content';
import { LEGAL_UPDATED } from '@/lib/legal-entity';
import { LEGAL_SLUGS } from '@/lib/legal';
import { LOCALES } from '@/lib/i18n';
import { SITE_URL as SITE } from '@/lib/site-url';

export const dynamic = 'force-static';

export default function sitemap(): MetadataRoute.Sitemap {
  const out: MetadataRoute.Sitemap = [
    ...(['', '/es'] as const).map((p) => ({
      url: `${SITE}${p}/`,
      lastModified: new Date(),
      changeFrequency: 'monthly' as const,
      priority: 1,
      alternates: { languages: { en: `${SITE}/`, es: `${SITE}/es/` } },
    })),
  ];
  // Product pages and the Labs features page, each in both languages.
  for (const base of ['/office', '/labs', '/features']) {
    for (const p of [base, `/es${base}`]) {
      out.push({
        url: `${SITE}${p}/`,
        lastModified: new Date(),
        changeFrequency: 'monthly',
        priority: base === '/features' ? 0.8 : 0.9,
        alternates: { languages: { en: `${SITE}${base}/`, es: `${SITE}/es${base}/` } },
      });
    }
  }
  for (const base of ['/legal', ...LEGAL_SLUGS.map((s) => `/legal/${s}`)]) {
    for (const p of [base, `/es${base}`]) {
      out.push({
        url: `${SITE}${p}/`,
        lastModified: new Date(LEGAL_UPDATED),
        changeFrequency: 'yearly',
        priority: 0.4,
        alternates: { languages: { en: `${SITE}${base}/`, es: `${SITE}/es${base}/` } },
      });
    }
  }
  for (const slug of allSlugs()) {
    const locales = LOCALES.filter((l) => hasTranslation(l, slug) && getDoc(l, slug)?.frontmatter.status !== 'stub');
    if (!locales.length) continue;
    const languages = Object.fromEntries(locales.map((l) => [l, `${SITE}${docHref(l, slug)}`]));
    for (const l of locales) {
      const doc = getDoc(l, slug);
      out.push({
        url: `${SITE}${docHref(l, slug)}`,
        lastModified: doc?.frontmatter.updated ? new Date(doc.frontmatter.updated) : undefined,
        changeFrequency: 'monthly',
        priority: slug ? 0.7 : 0.9,
        alternates: locales.length > 1 ? { languages } : undefined,
      });
    }
  }
  return out;
}
