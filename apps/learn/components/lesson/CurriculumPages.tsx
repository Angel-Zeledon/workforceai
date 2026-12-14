/** Theory module pages (the curriculum home is the Labs page, see ProductPages.tsx), shared by the en and es routes. */
import type { Metadata } from 'next';
import Link from 'next/link';
import { notFound } from 'next/navigation';

import { LessonList, LessonSidebar, ModuleProgress } from '@/components/lesson/ProgressWidgets';
import { getModule, getModules, labsHref, moduleHref, MODULES } from '@/lib/curriculum';
import { LOCALES, OG_LOCALE, t, type Locale } from '@/lib/i18n';
import { LEARN_URL } from '@/lib/urls';

function languages(path: (l: Locale) => string): Record<string, string> {
  return { ...Object.fromEntries(LOCALES.map((l) => [l, path(l)])), 'x-default': path('en') };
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
    openGraph: { url: `${LEARN_URL}${moduleHref(locale, module)}`, title: `${m.title} · Mymlflow Learning`, description: m.description, locale: OG_LOCALE[locale] },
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
        labels={{ menu: d.menu, close: d.close, allModules: d.allModules, homeHref: labsHref(locale) }}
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
