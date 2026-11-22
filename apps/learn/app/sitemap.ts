/**
 * `/sitemap.xml`: home and module pages in both locales, plus every lesson
 * that is written (not a stub) in each locale that has a real translation,
 * with hreflang alternates.
 */
import type { MetadataRoute } from 'next';

import { allLessonSlugs, getLesson, hasTranslation, homeHref, lessonHref, moduleHref, MODULES } from '@/lib/curriculum';
import { LOCALES } from '@/lib/i18n';
import { LEARN_URL } from '@/lib/urls';

export const dynamic = 'force-static';

export default function sitemap(): MetadataRoute.Sitemap {
  const abs = (p: string) => `${LEARN_URL}${p}`;
  const both = (path: (l: (typeof LOCALES)[number]) => string) =>
    Object.fromEntries(LOCALES.map((l) => [l, abs(path(l))]));
  const out: MetadataRoute.Sitemap = LOCALES.map((l) => ({
    url: abs(homeHref(l)),
    changeFrequency: 'weekly' as const,
    priority: 1,
    alternates: { languages: both(homeHref) },
  }));
  for (const m of MODULES) {
    for (const l of LOCALES) {
      out.push({ url: abs(moduleHref(l, m.slug)), changeFrequency: 'monthly', priority: 0.6, alternates: { languages: both((x) => moduleHref(x, m.slug)) } });
    }
  }
  for (const slug of allLessonSlugs()) {
    const locales = LOCALES.filter((l) => hasTranslation(l, slug) && getLesson(l, slug)?.frontmatter.status !== 'stub');
    const languages = Object.fromEntries(locales.map((l) => [l, abs(lessonHref(l, slug))]));
    for (const l of locales) {
      const updated = getLesson(l, slug)?.frontmatter.updated;
      out.push({
        url: abs(lessonHref(l, slug)),
        lastModified: updated ? new Date(updated) : undefined,
        changeFrequency: 'monthly',
        priority: 0.8,
        alternates: locales.length > 1 ? { languages } : undefined,
      });
    }
  }
  return out;
}
