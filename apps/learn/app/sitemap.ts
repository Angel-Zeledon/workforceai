/**
 * `/sitemap.xml`: home and module pages in both locales, plus every lesson
 * that is written (not a stub) in each locale that has a real translation,
 * with hreflang alternates. Courses: the catalog, each course page, each step
 * in the locales that have a real file, and /verify/. Exam, sign-in and
 * certificates pages are private (noindex) and left out.
 */
import type { MetadataRoute } from 'next';

import { catalogHref, courseHref, stepHref, verifyHref } from '@/lib/course-links';
import { COURSE_IDS, courseStepKeys, getCourseDef, hasStepTranslation } from '@/lib/courses';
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
  for (const l of LOCALES) {
    out.push({ url: abs(catalogHref(l)), changeFrequency: 'weekly', priority: 0.9, alternates: { languages: both(catalogHref) } });
  }
  for (const course of COURSE_IDS.filter((id) => getCourseDef(id))) {
    for (const l of LOCALES) {
      out.push({
        url: abs(courseHref(l, course)),
        changeFrequency: 'monthly',
        priority: 0.9,
        alternates: { languages: both((x) => courseHref(x, course)) },
      });
    }
    for (const key of courseStepKeys(course)) {
      const locales = LOCALES.filter((l) => hasStepTranslation(l, course, key));
      const languages = Object.fromEntries(locales.map((l) => [l, abs(stepHref(l, course, key))]));
      for (const l of locales) {
        out.push({
          url: abs(stepHref(l, course, key)),
          changeFrequency: 'monthly',
          priority: 0.7,
          alternates: locales.length > 1 ? { languages } : undefined,
        });
      }
    }
  }
  for (const l of LOCALES) {
    out.push({ url: abs(verifyHref(l)), changeFrequency: 'yearly', priority: 0.3, alternates: { languages: both((x) => verifyHref(x)) } });
  }
  return out;
}
