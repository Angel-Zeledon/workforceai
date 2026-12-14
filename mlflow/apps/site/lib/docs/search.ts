/** Static search index for the docs, one JSON file per locale. */
import { productOfSlug } from '@/lib/docs/nav';
import { t } from '@/lib/i18n';
import { allSlugs, docHref, getDoc, getHeadings, plainText, sectionOf } from '@/lib/docs/content';
import type { Locale } from '@/lib/i18n';

export interface SearchEntry {
  href: string;
  title: string;
  description: string;
  section: string;
  /** Which product's docs the page belongs to (Office pages are in the same index). */
  product: 'labs' | 'office';
  headings: { id: string; text: string }[];
  text: string;
}

export function buildSearchIndex(locale: Locale): SearchEntry[] {
  return allSlugs().map((slug) => {
    const doc = getDoc(locale, slug);
    const section = sectionOf(slug);
    const product = productOfSlug(slug);
    const sectionTitle = section ? (section.title[locale] ?? section.title.en) : '';
    return {
      href: docHref(locale, slug),
      title: doc?.frontmatter.title ?? slug,
      description: doc?.frontmatter.description ?? '',
      section: `${product === 'office' ? t(locale).office : t(locale).labs} · ${sectionTitle}`,
      product,
      headings: doc ? getHeadings(doc.body).map((h) => ({ id: h.id, text: h.text })) : [],
      text: doc ? plainText(doc.body) : '',
    };
  });
}
