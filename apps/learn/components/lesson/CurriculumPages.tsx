/** Curriculum home and module pages, shared by the en and es routes. */
import type { Metadata } from 'next';
import Link from 'next/link';
import { notFound } from 'next/navigation';
import { ArrowRight } from 'lucide-react';

import { LessonList, LessonSidebar, ModuleProgress } from '@/components/lesson/ProgressWidgets';
import { getModule, getModules, homeHref, moduleHref, MODULES } from '@/lib/curriculum';
import { LOCALES, OG_LOCALE, t, type Locale } from '@/lib/i18n';
import { LEARN_URL } from '@/lib/urls';

function languages(path: (l: Locale) => string): Record<string, string> {
  return { ...Object.fromEntries(LOCALES.map((l) => [l, path(l)])), 'x-default': path('en') };
}

export function homeMetadata(locale: Locale): Metadata {
  const d = t(locale);
  return {
    title: { absolute: `${d.heroTitle} · mlflow learning` },
    description: d.heroBody,
    alternates: { canonical: homeHref(locale), languages: languages(homeHref) },
    openGraph: { url: `${LEARN_URL}${homeHref(locale)}`, title: d.heroTitle, description: d.heroBody, locale: OG_LOCALE[locale] },
  };
}

export function HomePage({ locale }: { locale: Locale }) {
  const d = t(locale);
  const modules = getModules(locale);
  const first = modules[0]?.lessons[0];
  const lessonCount = modules.reduce((n, m) => n + m.lessons.length, 0);
  return (
    <div className="mx-auto max-w-6xl px-4 py-12 sm:px-6 sm:py-16">
      <section className="max-w-3xl">
        <h1 className="text-3xl font-semibold tracking-tight text-ink-900 sm:text-4xl">{d.heroTitle}</h1>
        <p className="mt-4 text-[17px] leading-7 text-ink-600">{d.heroBody}</p>
        <div className="mt-6 flex flex-wrap items-center gap-4">
          {first && (
            <Link
              href={first.href}
              className="inline-flex items-center gap-1.5 rounded-[9px] bg-accent-600 px-4 py-2 text-sm font-medium text-white hover:bg-accent-700"
            >
              {d.start}
              <ArrowRight className="h-4 w-4" aria-hidden />
            </Link>
          )}
          <span className="text-sm text-ink-500">
            {modules.length} {d.module.toLowerCase()}s &middot; {lessonCount} {d.lessons}
          </span>
        </div>
      </section>

      <ol className="mt-12 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {modules.map((m, i) => (
          <li key={m.slug} className="flex flex-col rounded-[14px] border border-line bg-surface p-5">
            <span className="text-xs font-medium text-accent-700">
              {d.module} {i + 1}
            </span>
            <Link href={m.href} className="mt-1 text-base font-semibold text-ink-900 hover:text-accent-700">
              {m.title}
            </Link>
            <p className="mt-1.5 flex-1 text-sm leading-6 text-ink-600">{m.description}</p>
            <p className="mt-3 text-xs text-ink-500">
              {m.lessons.length} {d.lessons}
            </p>
            <ModuleProgress slugs={m.lessons.map((l) => l.slug)} template={d.progress} />
          </li>
        ))}
      </ol>
    </div>
  );
}

export function moduleStaticParams(): { module: string }[] {
  return MODULES.map((m) => ({ module: m.slug }));
}

export function moduleMetadata(locale: Locale, module: string): Metadata {
  const m = getModule(locale, module);
  if (!m) return {};
  return {
    title: m.title,
    description: m.description,
    alternates: { canonical: moduleHref(locale, module), languages: languages((l) => moduleHref(l, module)) },
    openGraph: { url: `${LEARN_URL}${moduleHref(locale, module)}`, title: `${m.title} · mlflow learning`, description: m.description, locale: OG_LOCALE[locale] },
  };
}

export function ModulePage({ locale, module }: { locale: Locale; module: string }) {
  const d = t(locale);
  const modules = getModules(locale);
  const m = modules.find((x) => x.slug === module);
  if (!m) notFound();
  const index = modules.indexOf(m) + 1;
  return (
    <div className="mx-auto w-full max-w-[90rem] px-4 sm:px-6 lg:flex lg:gap-10">
      <LessonSidebar
        modules={modules}
        currentModule={m.slug}
        labels={{ menu: d.menu, close: d.close, allModules: d.allModules, homeHref: homeHref(locale) }}
      />
      <div className="min-w-0 max-w-3xl flex-1 py-8 lg:py-10">
        <p className="text-xs font-medium text-accent-700">
          {d.module} {index}
        </p>
        <h1 className="mt-1 text-3xl font-semibold tracking-tight text-ink-900">{m.title}</h1>
        <p className="mt-3 text-[17px] leading-7 text-ink-600">{m.description}</p>
        <ModuleProgress slugs={m.lessons.map((l) => l.slug)} template={d.progress} />
        <div className="mt-8 rounded-[14px] border border-line p-3">
          <LessonList module={m} />
        </div>
      </div>
    </div>
  );
}
