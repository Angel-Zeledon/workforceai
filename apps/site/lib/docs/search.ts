/** Static search index for the docs, one JSON file per locale. */
import { allSlugs, docHref, getDoc, getHeadings, plainText, sectionOf } from '@/lib/docs/content';
import type { Locale } from '@/lib/i18n';

export interface SearchEntry {
  href: string;
  title: string;
  description: string;
  section: string;
  headings: { id: string; text: string }[];
  text: string;
}

export function buildSearchIndex(locale: Locale): SearchEntry[] {
  return allSlugs().map((slug) => {
    const doc = getDoc(locale, slug);
    const section = sectionOf(slug);
    return {
      href: docHref(locale, slug),
      title: doc?.frontmatter.title ?? slug,
      description: doc?.frontmatter.description ?? '',
      section: section ? (section.title[locale] ?? section.title.en) : '',
      headings: doc ? getHeadings(doc.body).map((h) => ({ id: h.id, text: h.text })) : [],
      text: doc ? plainText(doc.body) : '',
    };
  });
}
