/**
 * The two areas of learning.mymlflow.com: the home that presents them
 * (`/`, `/es`), mymlflow Office (`/office`) and mymlflow Labs (`/labs`,
 * with the theory curriculum). Server components shared by the en and es routes.
 */
import type { Metadata } from 'next';
import Link from 'next/link';
import { ArrowRight, Building2, FlaskConical, GraduationCap, Library } from 'lucide-react';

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
  const areas = [
    {
      key: 'office',
      icon: Building2,
      name: d.productOfficeFull,
      tagline: d.officeTagline,
      blurb: d.officeBlurb,
      audience: d.officeFor,
      href: productHref(locale, 'office'),
      stats: fmt(d.coursesCount, { n: office.length }),
      cta: d.officeSee,
    },
    {
      key: 'labs',
      icon: FlaskConical,
      name: d.productLabsFull,
      tagline: d.labsTagline,
      blurb: d.labsBlurb,
      audience: d.labsFor,
      href: productHref(locale, 'labs'),
      stats: `${fmt(d.coursesCount, { n: labs.length })} · ${lessons} ${d.lessons}`,
      cta: d.labsSee,
    },
  ];
  return (
    <div className="mx-auto max-w-6xl px-4 py-12 sm:px-6 sm:py-16">
      <section className="max-w-3xl">
        <h1 className="text-3xl font-semibold tracking-tight text-ink-900 sm:text-4xl">{d.homeTitle}</h1>
        <p className="mt-4 text-[17px] leading-7 text-ink-600">{d.homeBody}</p>
      </section>

      <h2 className="mt-10 text-xs font-semibold uppercase tracking-wider text-ink-500">{d.chooseArea}</h2>
      <ul className="mt-3 grid gap-4 md:grid-cols-2">
        {areas.map((area) => (
          <li key={area.key} className="flex flex-col rounded-[14px] border border-line bg-surface p-6">
            <span className="flex h-11 w-11 items-center justify-center rounded-full bg-accent-50 text-accent-600">
              <area.icon className="h-5 w-5" aria-hidden />
            </span>
            <h3 className="mt-4 text-xl font-semibold text-ink-900">
              <Link href={area.href} className="hover:text-accent-700">
                {area.name}
              </Link>
            </h3>
            <p className="mt-0.5 text-sm font-medium text-accent-700">{area.tagline}</p>
            <p className="mt-3 flex-1 text-sm leading-6 text-ink-600">{area.blurb}</p>
            <p className="mt-3 text-xs text-ink-500">
              {area.audience} &middot; {area.stats}
            </p>
            <div className="mt-4">
              <Link href={area.href} className={primaryBtn}>
                {area.cta}
                <ArrowRight className="h-4 w-4" aria-hidden />
              </Link>
            </div>
          </li>
        ))}
      </ul>

      <Link
        href={certificationHref(locale)}
        className="group mt-4 flex items-start gap-4 rounded-[14px] border border-line bg-surface p-5 transition-colors hover:border-accent-300 sm:items-center"
      >
        <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-accent-50 text-accent-600">
          <GraduationCap className="h-5 w-5" aria-hidden />
        </span>
        <span className="min-w-0 flex-1">
          <span className="block text-base font-semibold text-ink-900">{d.certification}</span>
          <span className="mt-0.5 block text-sm leading-6 text-ink-600">{d.certificationNote}</span>
        </span>
        <ArrowRight className="mt-1 h-4 w-4 shrink-0 text-ink-400 group-hover:text-accent-600 sm:mt-0" aria-hidden />
      </Link>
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
