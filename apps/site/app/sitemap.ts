/**
 * `/sitemap.xml` for the static export: the landing page plus every docs
 * page that is indexable (not a stub), in each locale that has a real
 * translation, with hreflang alternates.
 */
import type { MetadataRoute } from 'next';

import { allSlugs, docHref, getDoc, hasTranslation } from '@/lib/docs/content';
import { LOCALES } from '@/lib/i18n';
import { SITE_URL as SITE } from '@/lib/site-url';

export const dynamic = 'force-static';

export default function sitemap(): MetadataRoute.Sitemap {
  const out: MetadataRoute.Sitemap = [
    { url: `${SITE}/`, lastModified: new Date(), changeFrequency: 'monthly', priority: 1 },
  ];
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
