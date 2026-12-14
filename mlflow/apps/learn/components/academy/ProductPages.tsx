/**
 * The two areas of learning.mymlflow.com: the home that presents them
 * (`/`, `/es`), mymlflow Office (`/office`) and mymlflow Labs (`/labs`,
 * with the theory curriculum). Server components shared by the en and es routes.
 */
import type { Metadata } from 'next';
import Link from 'next/link';
import { ArrowRight, Building2, FlaskConical, Library } from 'lucide-react';

import { CertificationBand } from '@/components/academy/CertificationBand';
import { CourseCard } from '@/components/academy/CoursePages';
import { ModuleProgress } from '@/components/lesson/ProgressWidgets';
import { ta } from '@/lib/academy-i18n';
import { certificationHref, productHref } from '@/lib/course-links';
import { getCourseViews } from '@/lib/courses';
import { getModules, homeHref } from '@/lib/curriculum';
import { LOCALES, OG_LOCALE, fmt, t, type Locale } from '@/lib/i18n';
import { LEARN_URL, OFFICE_URL, LABS_URL } from '@/lib/urls';

function languages(path: (l: Locale) => string): Record<string, string> {
  return { ...Object.fromEntries(LOCALES.map((l) => [l, path(l)])), 'x-default': path('en') };
}

const primaryBtn =
  'inline-flex items-center gap-1.5 rounded-[9px] bg-accent-600 px-4 py-2 text-sm font-medium text-white hover:bg-accent-700';
const secondaryBtn =
  'inline-flex items-center gap-1.5 rounded-[9px] border border-line bg-surface px-4 py-2 text-sm font-medium text-ink-800 hover:border-accent-300 hover:text-accent-700';

// --------------------------------------------------------------------- home

export function homeMetadata(locale: Locale): Metadata {
  const d = t(locale);
  return {
    title: { absolute: `${d.homeMetaTitle} · Mymlflow Learning` },
    description: d.homeBody,
    alternates: { canonical: homeHref(locale), languages: languages(homeHref) },
    openGraph: { url: `${LEARN_URL}${homeHref(locale)}`, title: d.homeMetaTitle, description: d.homeBody, locale: OG_LOCALE[locale] },
  };
}

export function HomePage({ locale }: { locale: Locale }) {
  const d = t(locale);
  const office = getCourseViews(locale, 'office');
  const labs = getCourseViews(locale, 'labs');
  const lessons = getModules(locale).reduce((n, m) => n + m.lessons.length, 0);
  return (
    <div className="mx-auto max-w-6xl px-4 py-12 sm:px-6 sm:py-16">
      <section className="max-w-3xl">
        <h1 className="text-3xl font-semibold tracking-tight text-ink-900 sm:text-4xl">{d.homeTitle}</h1>
        <p className="mt-4 text-[17px] leading-7 text-ink-600">{d.homeBody}</p>
      </section>

      <section className="mt-10 rounded-[14px] border border-accent-200 bg-accent-50/40 p-6 sm:p-8">
        <span className="flex h-12 w-12 items-center justify-center rounded-full bg-surface text-accent-600 shadow-sm">
          <Building2 className="h-6 w-6" aria-hidden />
        </span>
        <h2 className="mt-4 text-2xl font-semibold text-ink-900">
          <Link href={productHref(locale, 'office')} className="hover:text-accent-700">
            {d.productOfficeFull}
          </Link>
        </h2>
        <p className="mt-0.5 text-sm font-medium text-accent-700">{d.officeTagline}</p>
        <p className="mt-3 max-w-3xl text-[15px] leading-7 text-ink-700">{d.officeBlurb}</p>
        <p className="mt-3 text-xs text-ink-500">
          {d.officeFor} &middot; {fmt(d.coursesCount, { n: office.length })}
        </p>
        <ul className="mt-5 grid gap-3 md:grid-cols-3">
          {office.map((c) => (
            <li key={c.id} className="rounded-[10px] border border-line bg-surface p-4">
              <Link href={c.href} className="text-sm font-semibold text-ink-900 hover:text-accent-700">
                {c.title}
              </Link>
              <p className="mt-1 line-clamp-3 text-xs leading-5 text-ink-600">{c.summary}</p>
            </li>
          ))}
        </ul>
        <div className="mt-5">
          <Link href={productHref(locale, 'office')} className={primaryBtn}>
            {d.officeSee}
            <ArrowRight className="h-4 w-4" aria-hidden />
          </Link>
        </div>
      </section>

      <section className="mt-6 flex flex-col gap-4 rounded-[14px] border border-line bg-surface p-5 sm:flex-row sm:items-center">
        <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-accent-50 text-accent-600">
          <FlaskConical className="h-5 w-5" aria-hidden />
        </span>
        <div className="min-w-0 flex-1">
          <h2 className="text-base font-semibold text-ink-900">{d.labsUpsellTitle}</h2>
          <p className="mt-0.5 text-sm leading-6 text-ink-600">{d.labsUpsellBody}</p>
          <p className="mt-1 text-xs text-ink-500">
            {d.labsFor} &middot; {fmt(d.coursesCount, { n: labs.length })} &middot; {lessons} {d.lessons}
          </p>
        </div>
        <Link href={productHref(locale, 'labs')} className={secondaryBtn}>
          {d.labsSee}
          <ArrowRight className="h-4 w-4" aria-hidden />
        </Link>
      </section>
    </div>
  );
}

// ------------------------------------------------------------ product pages

const COPY = {
  office: { title: 'officeTitle', lead: 'officeLead', meta: 'officeMetaDescription' },
  labs: { title: 'labsTitle', lead: 'labsLead', meta: 'labsMetaDescription' },
} as const;

export function productMetadata(locale: Locale, product: 'office' | 'labs'): Metadata {
  const d = t(locale);
  const c = COPY[product];
  const path = (l: Locale) => productHref(l, product);
  const description = d[c.meta];
  return {
    title: d[c.title],
    description,
    alternates: { canonical: path(locale), languages: languages(path) },
    openGraph: { url: `${LEARN_URL}${path(locale)}`, title: `${d[c.title]} · Mymlflow Learning`, description, locale: OG_LOCALE[locale] },
  };
}

export function ProductPage({ locale, product }: { locale: Locale; product: 'office' | 'labs' }) {
  const d = t(locale);
  const courses = getCourseViews(locale, product);
  const c = COPY[product];
  const modules = product === 'labs' ? getModules(locale) : [];
  const first = modules[0]?.lessons[0];
  const lessonCount = modules.reduce((n, m) => n + m.lessons.length, 0);
  return (
    <div className="mx-auto max-w-6xl px-4 py-12 sm:px-6 sm:py-16">
      <section className="max-w-3xl">
        <p className="text-xs font-semibold uppercase tracking-wider text-accent-700">
          {product === 'labs' ? d.productLabsFull : d.productOfficeFull}
        </p>
        <h1 className="mt-1 text-3xl font-semibold tracking-tight text-ink-900 sm:text-4xl">{d[c.title]}</h1>
        <p className="mt-4 text-[17px] leading-7 text-ink-600">{d[c.lead]}</p>
        {product === 'labs' && (
          <p className="mt-3 text-sm leading-6 text-ink-600">
            {d.labsComplement}{' '}
            <Link href={productHref(locale, 'office')} className="font-medium text-accent-700 hover:underline">
              {d.productOfficeFull}
            </Link>
          </p>
        )}
        <div className="mt-6 flex flex-wrap items-center gap-3">
          <a href={product === 'labs' ? LABS_URL : OFFICE_URL} className={primaryBtn}>
            {product === 'labs' ? d.openLabs : d.openOffice}
            <ArrowRight className="h-4 w-4" aria-hidden />
          </a>
          {product === 'labs' && (
            <Link href={certificationHref(locale)} className={secondaryBtn}>
              {ta(locale).goToExam}
            </Link>
          )}
        </div>
      </section>

      {product === 'labs' && <CertificationBand locale={locale} className="mt-10" />}

      <h2 className="mt-10 text-xl font-semibold text-ink-900">{product === 'labs' ? d.labsCoursesTitle : d.officeCoursesTitle}</h2>
      {product === 'office' && <p className="mt-1 text-sm text-ink-500">{d.officeNoCertificate}</p>}
      <ul className="mt-4 grid gap-4 md:grid-cols-2">
        {courses.map((course) => (
          <CourseCard key={course.id} c={course} locale={locale} />
        ))}
      </ul>

      {product === 'office' && (
        <section className="mt-12 flex flex-col gap-3 rounded-[14px] border border-line bg-canvas p-5 sm:flex-row sm:items-center">
          <FlaskConical className="h-5 w-5 shrink-0 text-accent-600" aria-hidden />
          <p className="min-w-0 flex-1 text-sm leading-6 text-ink-700">
            <span className="font-semibold text-ink-900">{d.labsUpsellTitle}</span> {d.labsUpsellBody}
          </p>
          <Link href={productHref(locale, 'labs')} className={secondaryBtn}>
            {d.labsSee}
            <ArrowRight className="h-4 w-4" aria-hidden />
          </Link>
        </section>
      )}

      {product === 'labs' && (
        <>
          <div className="mt-12 flex flex-wrap items-end justify-between gap-3">
            <div>
              <h2 className="flex items-center gap-2 text-xl font-semibold text-ink-900">
                <Library className="h-5 w-5 text-ink-400" aria-hidden />
                {d.labsTheoryTitle}
              </h2>
              <p className="mt-1 max-w-3xl text-sm leading-6 text-ink-600">{d.heroBody}</p>
            </div>
            {first && (
              <Link href={first.href} className={primaryBtn}>
                {d.start}
                <ArrowRight className="h-4 w-4" aria-hidden />
              </Link>
            )}
          </div>
          <p className="mt-2 text-sm text-ink-500">
            {modules.length} {d.module.toLowerCase()}s &middot; {lessonCount} {d.lessons}
          </p>
          <ol className="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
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
        </>
      )}
    </div>
  );
}
