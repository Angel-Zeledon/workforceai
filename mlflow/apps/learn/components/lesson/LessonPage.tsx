/**
 * One lesson: objectives, MDX body (intuition, picture, math, example,
 * mistakes), "Try it in mymlflow", links to the product docs, quiz, done
 * button and next lesson. Shared by `/` (en) and `/es` routes.
 */
import type { Metadata } from 'next';
import Link from 'next/link';
import { notFound } from 'next/navigation';
import { ArrowLeft, ArrowRight, BookOpen, ChevronRight, Clock, ExternalLink, Languages, PenLine, Target, Wrench } from 'lucide-react';

import { diagrams } from '@/components/diagrams';
import { LessonSidebar, DoneButton } from '@/components/lesson/ProgressWidgets';
import { Quiz } from '@/components/lesson/Quiz';
import { Toc } from '@/components/lesson/Toc';
import { M, MathBlock } from '@/components/mdx/Math';
import { createMdxComponents, MdxContent } from '@/components/mdx/MdxContent';
import {
  allLessonSlugs,
  getHeadings,
  getLesson,
  getModule,
  getModules,
  hasTranslation,
  labsHref,
  lessonHref,
  neighbours,
} from '@/lib/curriculum';
import docsCatalog from '@/lib/docs-catalog.json';
import { LOCALES, OG_LOCALE, fmt, localePrefix, localizeHref, t, type Locale } from '@/lib/i18n';
import { appLink, LEARN_URL, SITE_URL } from '@/lib/urls';

type DocsCatalog = Record<string, { title: { en: string; es?: string } }>;
const DOCS = docsCatalog as DocsCatalog;

export function lessonStaticParams(): { module: string; lesson: string }[] {
  return allLessonSlugs().map((s) => {
    const [module, lesson] = s.split('/');
    return { module, lesson };
  });
}

export function lessonMetadata(locale: Locale, slug: string): Metadata {
  const lesson = getLesson(locale, slug);
  if (!lesson) return {};
  const languages: Record<string, string> = {};
  for (const l of LOCALES) if (hasTranslation(l, slug)) languages[l] = lessonHref(l, slug);
  if (Object.keys(languages).length > 1) languages['x-default'] = lessonHref('en', slug);
  const indexable = !lesson.fallback && lesson.frontmatter.status !== 'stub';
  return {
    title: lesson.frontmatter.title,
    description: lesson.frontmatter.description,
    alternates: {
      canonical: lesson.fallback ? lessonHref('en', slug) : lessonHref(locale, slug),
      languages: Object.keys(languages).length > 1 ? languages : undefined,
    },
    openGraph: {
      type: 'article',
      url: `${LEARN_URL}${lessonHref(locale, slug)}`,
      title: `${lesson.frontmatter.title} · Mymlflow Learning`,
      description: lesson.frontmatter.description,
      siteName: 'Mymlflow Learning',
      locale: OG_LOCALE[locale],
    },
    robots: indexable ? { index: true, follow: true } : { index: false, follow: true },
  };
}

export function LessonPage({ locale, slug }: { locale: Locale; slug: string }) {
  const lesson = getLesson(locale, slug);
  if (!lesson) notFound();
  const d = t(locale);
  const fm = lesson.frontmatter;
  const mod = getModule(locale, lesson.module);
  const { prev, next, index, total } = neighbours(locale, slug);
  const headings = getHeadings(lesson.body);
  const components = {
    ...createMdxComponents((href) => localizeHref(href, locale)),
    M,
    MathBlock,
    ...diagrams,
  };
  const prereqs = fm.prerequisites
    .map((p) => ({ slug: p, lesson: getLesson(locale, p) }))
    .filter((p) => p.lesson);
  const docs = fm.docs.filter((s) => DOCS[s]);

  return (
    <div className="mx-auto w-full max-w-[90rem] px-4 sm:px-6 lg:flex lg:gap-10">
      <LessonSidebar
        modules={getModules(locale)}
        currentModule={lesson.module}
        currentLesson={slug}
        labels={{ menu: d.menu, close: d.close, allModules: d.allModules, homeHref: labsHref(locale) }}
      />
      <div className="flex min-w-0 flex-1 gap-10">
        <article className="min-w-0 max-w-3xl flex-1 py-8 lg:py-10">
          <nav aria-label="Breadcrumb" className="mb-4 flex flex-wrap items-center gap-1 text-xs text-ink-500">
            <Link href={labsHref(locale)} className="hover:text-ink-900">
              {d.learn}
            </Link>
            {mod && (
              <>
                <ChevronRight className="h-3 w-3" aria-hidden />
                <Link href={mod.href} className="hover:text-ink-900">
                  {mod.title}
                </Link>
              </>
            )}
          </nav>
          <h1 className="text-3xl font-semibold tracking-tight text-ink-900 sm:text-[2rem]">{fm.title}</h1>
          {fm.description && <p className="mt-3 text-[17px] leading-7 text-ink-600">{fm.description}</p>}
          <p className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-ink-500">
            <span>{fmt(d.lessonOf, { n: index, m: total })}</span>
            <span className="inline-flex items-center gap-1">
              <Clock className="h-3 w-3" aria-hidden />
              {fmt(d.minutes, { n: fm.minutes })}
            </span>
            <span className="rounded-md border border-line px-1.5 py-px">{d.level[fm.level] ?? fm.level}</span>
          </p>

          {lesson.fallback && (
            <p className="mt-5 flex items-start gap-2 rounded-xl border border-line bg-canvas px-4 py-3 text-sm text-ink-600">
              <Languages className="mt-0.5 h-4 w-4 shrink-0 text-ink-400" aria-hidden />
              {d.notTranslated}
            </p>
          )}
          {fm.status === 'stub' && (
            <p className="mt-5 flex items-start gap-2 rounded-xl border border-dashed border-ink-300 px-4 py-3 text-sm text-ink-600">
              <PenLine className="mt-0.5 h-4 w-4 shrink-0 text-ink-400" aria-hidden />
              {d.stub}
            </p>
          )}

          {(fm.objectives.length > 0 || prereqs.length > 0) && (
            <div className="mt-6 grid gap-3 sm:grid-cols-[1fr_auto]">
              {fm.objectives.length > 0 && (
                <section className="rounded-xl border border-line bg-canvas px-4 py-3">
                  <h2 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-ink-500">
                    <Target className="h-3.5 w-3.5 text-accent-600" aria-hidden />
                    {d.youWillLearn}
                  </h2>
                  <ul className="mt-2 list-disc space-y-1 pl-5 text-sm leading-6 text-ink-700 marker:text-ink-400">
                    {fm.objectives.map((o) => (
                      <li key={o}>{o}</li>
                    ))}
                  </ul>
                </section>
              )}
              {prereqs.length > 0 && (
                <section className="rounded-xl border border-line px-4 py-3 sm:max-w-[15rem]">
                  <h2 className="text-xs font-semibold uppercase tracking-wider text-ink-500">{d.before}</h2>
                  <ul className="mt-2 space-y-1 text-sm leading-6">
                    {prereqs.map((p) => (
                      <li key={p.slug}>
                        <Link href={lessonHref(locale, p.slug)} className="text-accent-700 hover:underline">
                          {p.lesson?.frontmatter.title}
                        </Link>
                      </li>
                    ))}
                  </ul>
                </section>
              )}
            </div>
          )}

          <div className="mt-8" lang={lesson.locale}>
            <MdxContent source={lesson.body} components={components} />
          </div>

          {fm.tryIt && fm.tryIt.label && (
            <section className="mt-12 rounded-[14px] border border-accent-200 bg-accent-50/50 p-5">
              <h2 className="flex items-center gap-2 text-base font-semibold text-ink-900">
                <Wrench className="h-4 w-4 text-accent-600" aria-hidden />
                {d.tryIt}
              </h2>
              <p className="mt-1 text-sm font-medium text-ink-800">{fm.tryIt.label}</p>
              {fm.tryIt.steps.length > 0 && (
                <ol className="mt-2 list-decimal space-y-1 pl-5 text-sm leading-6 text-ink-700 marker:text-ink-400">
                  {fm.tryIt.steps.map((s) => (
                    <li key={s}>{s}</li>
                  ))}
                </ol>
              )}
              <a
                href={appLink(fm.tryIt.section)}
                className="mt-4 inline-flex items-center gap-1.5 rounded-[9px] bg-accent-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-accent-700"
              >
                {d.tryItOpen}
                <ExternalLink className="h-3.5 w-3.5" aria-hidden />
              </a>
            </section>
          )}

          {docs.length > 0 && (
            <section className="mt-6">
              <h2 className="flex items-center gap-2 text-sm font-semibold text-ink-900">
                <BookOpen className="h-4 w-4 text-ink-400" aria-hidden />
                {d.readDocs}
              </h2>
              <ul className="mt-2 grid gap-2 sm:grid-cols-2">
                {docs.map((s) => (
                  <li key={s}>
                    <a
                      href={`${SITE_URL}${localePrefix(locale)}/docs/${s}/`}
                      className="group flex items-center justify-between gap-2 rounded-lg border border-line px-3 py-2 text-sm text-ink-800 hover:border-accent-300"
                    >
                      {DOCS[s].title[locale] ?? DOCS[s].title.en}
                      <ArrowRight className="h-3.5 w-3.5 shrink-0 text-ink-400 group-hover:text-accent-600" aria-hidden />
                    </a>
                  </li>
                ))}
              </ul>
            </section>
          )}

          <Quiz
            slug={slug}
            questions={fm.quiz}
            labels={{ title: d.quiz, check: d.check, retry: d.retry, correct: d.correct, incorrect: d.incorrect, score: d.score }}
          />

          <div className="mt-8 flex flex-wrap items-center justify-between gap-3 border-t border-line pt-6">
            <DoneButton slug={slug} markLabel={d.markDone} doneLabel={d.done} />
          </div>
          {(prev || next) && (
            <nav className="mt-4 grid gap-3 sm:grid-cols-2" aria-label={`${d.previousLesson} / ${d.nextLesson}`}>
              {prev ? (
                <Link href={prev.href} className="rounded-xl border border-line p-3 transition-colors hover:border-accent-300">
                  <span className="flex items-center gap-1 text-xs text-ink-500">
                    <ArrowLeft className="h-3 w-3" aria-hidden />
                    {d.previousLesson}
                  </span>
                  <span className="mt-1 block text-sm font-medium text-ink-900">{prev.title}</span>
                </Link>
              ) : (
                <span />
              )}
              {next && (
                <Link href={next.href} className="rounded-xl border border-line p-3 text-right transition-colors hover:border-accent-300">
                  <span className="flex items-center justify-end gap-1 text-xs text-ink-500">
                    {d.nextLesson}
                    <ArrowRight className="h-3 w-3" aria-hidden />
                  </span>
                  <span className="mt-1 block text-sm font-medium text-ink-900">{next.title}</span>
                </Link>
              )}
            </nav>
          )}
        </article>
        <aside className="sticky top-16 hidden h-[calc(100vh-4rem)] w-52 shrink-0 overflow-y-auto py-10 xl:block">
          <Toc headings={headings} title={d.onThisPage} />
        </aside>
      </div>
    </div>
  );
}
