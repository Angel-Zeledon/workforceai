/**
 * One docs page: breadcrumbs, title, notices, MDX body, "Learn the theory"
 * links, prev/next, and the "On this page" column. Shared by the English
 * (`/docs`) and Spanish (`/es/docs`) routes.
 */
import type { Metadata } from 'next';
import Link from 'next/link';
import { notFound } from 'next/navigation';
import { ArrowLeft, ArrowRight, ChevronRight, GraduationCap, Languages, PenLine } from 'lucide-react';

import { createMdxComponents, MdxContent } from '@/components/mdx/MdxContent';
import { Toc } from '@/components/docs/Toc';
import { learnHref } from '@/lib/app-url';
import {
  allSlugs,
  docHref,
  getDoc,
  getHeadings,
  hasTranslation,
  prevNext,
  sectionOf,
} from '@/lib/docs/content';
import { productOfSlug } from '@/lib/docs/nav';
import { LOCALES, OG_LOCALE, localePrefix, localizeHref, t, type Locale } from '@/lib/i18n';
import { SITE_URL } from '@/lib/site-url';
import catalog from '@/lib/learn-catalog.json';

type Catalog = Record<string, { module: string; title: { en: string; es?: string } }>;
const LESSONS = catalog as Catalog;

export function docsStaticParams(): { slug: string[] }[] {
  return allSlugs().map((slug) => ({ slug: slug ? slug.split('/') : [] }));
}

export function docsMetadata(locale: Locale, slugParts: string[] | undefined): Metadata {
  const slug = (slugParts ?? []).join('/');
  const doc = getDoc(locale, slug);
  if (!doc) return {};
  const url = docHref(locale, slug);
  const languages: Record<string, string> = {};
  for (const l of LOCALES) if (hasTranslation(l, slug)) languages[l] = docHref(l, slug);
  if (Object.keys(languages).length > 1) languages['x-default'] = docHref('en', slug);
  // Untranslated fallbacks and unfinished stubs stay out of search engines.
  const indexable = !doc.fallback && doc.frontmatter.status !== 'stub';
  const title = slug ? doc.frontmatter.title : t(locale).documentation;
  const names = locale === 'es' ? { office: 'mymlflow Oficinas', labs: 'mymlflow Laboratorio' } : { office: 'mymlflow Office', labs: 'mymlflow Labs' };
  const product = names[productOfSlug(slug)];
  return {
    title,
    description: doc.frontmatter.description,
    alternates: {
      canonical: doc.fallback ? docHref('en', slug) : url,
      languages: Object.keys(languages).length > 1 ? languages : undefined,
    },
    openGraph: {
      type: 'article',
      url: `${SITE_URL}${url}`,
      title: `${title} · ${product} docs`,
      description: doc.frontmatter.description,
      siteName: 'mymlflow',
      locale: OG_LOCALE[locale],
    },
    robots: indexable ? { index: true, follow: true } : { index: false, follow: true },
  };
}

function lessonHref(locale: Locale, slug: string): string {
  return learnHref('labs', localePrefix(locale), slug);
}

export function DocsPage({ locale, slugParts }: { locale: Locale; slugParts: string[] | undefined }) {
  const slug = (slugParts ?? []).join('/');
  const doc = getDoc(locale, slug);
  if (!doc) notFound();
  const d = t(locale);
  const section = sectionOf(slug);
  const product = productOfSlug(slug);
  const headings = getHeadings(doc.body);
  const { prev, next } = prevNext(locale, slug);
  const components = createMdxComponents((href) => localizeHref(href, locale));
  const lessons = doc.frontmatter.lessons.filter((s) => LESSONS[s]);

  return (
    <div className="flex gap-10">
      <article className="min-w-0 max-w-3xl flex-1 py-8 lg:py-10">
        <nav aria-label="Breadcrumb" className="mb-4 flex flex-wrap items-center gap-1 text-xs text-ink-500">
          <Link href={docHref(locale, '')} className="hover:text-ink-900">
            {d.docs}
          </Link>
          {product === 'office' && (
            <>
              <ChevronRight className="h-3 w-3" aria-hidden />
              <Link href={docHref(locale, 'office')} className="hover:text-ink-900">
                {d.office}
              </Link>
            </>
          )}
          {section && slug && slug !== 'office' && (
            <>
              <ChevronRight className="h-3 w-3" aria-hidden />
              <span>{section.title[locale] ?? section.title.en}</span>
            </>
          )}
        </nav>

        <h1 className="text-3xl font-semibold tracking-tight text-ink-900 sm:text-[2rem]">{doc.frontmatter.title}</h1>
        {doc.frontmatter.description && <p className="mt-3 text-[17px] leading-7 text-ink-600">{doc.frontmatter.description}</p>}

        {doc.fallback && (
          <p className="mt-5 flex items-start gap-2 rounded-xl border border-line bg-canvas px-4 py-3 text-sm text-ink-600">
            <Languages className="mt-0.5 h-4 w-4 shrink-0 text-ink-400" aria-hidden />
            {d.notTranslated}
          </p>
        )}
        {doc.frontmatter.status === 'stub' && (
          <p className="mt-5 flex items-start gap-2 rounded-xl border border-dashed border-ink-300 px-4 py-3 text-sm text-ink-600">
            <PenLine className="mt-0.5 h-4 w-4 shrink-0 text-ink-400" aria-hidden />
            {d.stub}
          </p>
        )}

        <div className="mt-8" lang={doc.locale}>
          <MdxContent source={doc.body} components={components} />
        </div>

        {lessons.length > 0 && (
          <section className="mt-12 break-inside-avoid rounded-[14px] border border-line bg-canvas p-5">
            <h2 className="flex items-center gap-2 text-sm font-semibold text-ink-900">
              <GraduationCap className="h-4 w-4 text-accent-600" aria-hidden />
              {d.learnTheory}
            </h2>
            <p className="mt-1 text-sm text-ink-500">{d.learnTheoryHint}</p>
            <ul className="mt-3 grid gap-2 sm:grid-cols-2">
              {lessons.map((s) => (
                <li key={s}>
                  <a
                    href={lessonHref(locale, s)}
                    className="group flex items-center justify-between gap-2 rounded-lg border border-line bg-surface px-3 py-2 text-sm text-ink-800 transition-colors hover:border-accent-300"
                  >
                    {LESSONS[s].title[locale] ?? LESSONS[s].title.en}
                    <ArrowRight className="h-3.5 w-3.5 shrink-0 text-ink-400 group-hover:text-accent-600" aria-hidden />
                  </a>
                </li>
              ))}
            </ul>
          </section>
        )}

        {(prev || next) && (
          <nav className="mt-12 grid gap-3 border-t border-line pt-6 sm:grid-cols-2 print:hidden" aria-label={`${d.previous} / ${d.next}`}>
            {prev ? (
              <Link href={prev.href} className="group rounded-xl border border-line p-3 transition-colors hover:border-accent-300">
                <span className="flex items-center gap-1 text-xs text-ink-500">
                  <ArrowLeft className="h-3 w-3" aria-hidden />
                  {d.previous}
                </span>
                <span className="mt-1 block text-sm font-medium text-ink-900">{prev.title}</span>
              </Link>
            ) : (
              <span />
            )}
            {next && (
              <Link href={next.href} className="group rounded-xl border border-line p-3 text-right transition-colors hover:border-accent-300">
                <span className="flex items-center justify-end gap-1 text-xs text-ink-500">
                  {d.next}
                  <ArrowRight className="h-3 w-3" aria-hidden />
                </span>
                <span className="mt-1 block text-sm font-medium text-ink-900">{next.title}</span>
              </Link>
            )}
          </nav>
        )}
        {doc.frontmatter.updated && (
          <p className="mt-6 text-xs text-ink-400">
            {d.updated} {doc.frontmatter.updated}
          </p>
        )}
      </article>

      <aside className="docs-scroll sticky top-16 hidden h-[calc(100vh-4rem)] w-52 shrink-0 overflow-y-auto py-10 xl:block print:!hidden">
        <Toc headings={headings} title={d.onThisPage} />
      </aside>
    </div>
  );
}
