/**
 * Course catalog, course page and step page (server components), plus the
 * metadata and static params of every academy route. Shared by the en (`/`)
 * and es (`/es`) routes.
 */
import type { Metadata } from 'next';
import Link from 'next/link';
import { notFound } from 'next/navigation';
import {
  ArrowLeft,
  ArrowRight,
  BookOpen,
  ChevronRight,
  CircleCheckBig,
  Clock,
  ExternalLink,
  GraduationCap,
  Languages,
  Layers,
  Library,
  PlayCircle,
  Target,
} from 'lucide-react';

import { CertificatesClient } from '@/components/academy/CertificatesClient';
import { CertificationBand } from '@/components/academy/CertificationBand';
import {
  CatalogProgress,
  CourseCta,
  CourseProgressCard,
  CourseSidebar,
  ExamCards,
  KindBadge,
  ModuleList,
  SignInPrompt,
  StepDoneButton,
} from '@/components/academy/CourseWidgets';
import { ExamClient } from '@/components/academy/ExamClient';
import { SignInLanding } from '@/components/academy/SignInLanding';
import { VerifyClient } from '@/components/academy/VerifyClient';
import { diagrams } from '@/components/diagrams';
import { M, MathBlock } from '@/components/mdx/Math';
import { createMdxComponents, MdxContent } from '@/components/mdx/MdxContent';
import { ta } from '@/lib/academy-i18n';
import {
  catalogHref,
  CERTIFICATION_COURSE,
  certificatesHref,
  certificationHref,
  courseHref,
  examHref,
  productHref,
  signinHref,
  stepHref,
  verifyHref,
} from '@/lib/course-links';
import {
  allCourseStepParams,
  courseStaticParams,
  getCourseView,
  getCourseViews,
  getStep,
  hasStepTranslation,
  stepPosition,
} from '@/lib/courses';
import { getLesson, getModules, labsHref, lessonHref } from '@/lib/curriculum';
import docsCatalog from '@/lib/docs-catalog.json';
import type { CourseView } from '@/lib/course-links';
import { LOCALES, OG_LOCALE, fmt, localePrefix, localizeHref, t, type Locale } from '@/lib/i18n';
import { appLink, DEMO_URL, LEARN_URL, OFFICE_URL, officeLink, SITE_URL } from '@/lib/urls';

type DocsCatalog = Record<string, { title: { en: string; es?: string } }>;
const DOCS = docsCatalog as DocsCatalog;

const card = 'rounded-[14px] border border-line bg-surface';
const primaryBtn =
  'inline-flex items-center gap-1.5 rounded-[9px] bg-accent-600 px-4 py-2 text-sm font-medium text-white hover:bg-accent-700';
const secondaryBtn =
  'inline-flex items-center gap-1.5 rounded-[9px] border border-line bg-surface px-4 py-2 text-sm font-medium text-ink-800 hover:border-accent-300 hover:text-accent-700';

function languages(path: (l: Locale) => string): Record<string, string> {
  return { ...Object.fromEntries(LOCALES.map((l) => [l, path(l)])), 'x-default': path('en') };
}

const noindex = { index: false, follow: true } as const;

// ------------------------------------------------------------------ catalog

export function catalogMetadata(locale: Locale): Metadata {
  const a = ta(locale);
  return {
    title: a.coursesTitle,
    description: a.coursesMetaDescription,
    alternates: { canonical: catalogHref(locale), languages: languages(catalogHref) },
    openGraph: {
      url: `${LEARN_URL}${catalogHref(locale)}`,
      title: `${a.coursesTitle} · Mymlflow Learning`,
      description: a.coursesMetaDescription,
      locale: OG_LOCALE[locale],
    },
  };
}

export function CourseCard({ c, locale }: { c: CourseView; locale: Locale }) {
  const a = ta(locale);
  const d = t(locale);
  const labs = c.product === 'labs';
  return (
    <li className={`${card} flex flex-col p-5`}>
      <div className="flex flex-wrap items-center gap-2 text-xs text-ink-500">
        <span className="rounded-md bg-accent-50 px-1.5 py-px font-medium text-accent-700">
          {labs ? d.productLabsFull : d.productOfficeFull}
        </span>
        <span className="rounded-md border border-line px-1.5 py-px">{d.level[c.level] ?? c.level}</span>
        <span className="inline-flex items-center gap-1">
          <Clock className="h-3 w-3" aria-hidden />
          {fmt(a.hours, { n: c.hours })}
        </span>
        <span className="inline-flex items-center gap-1">
          <Layers className="h-3 w-3" aria-hidden />
          {fmt(a.modulesCount, { n: c.modules.length })}
        </span>
        <span>{fmt(a.stepsCount, { n: c.stepCount })}</span>
      </div>
      <h2 className="mt-2 text-lg font-semibold text-ink-900">
        <Link href={c.href} className="hover:text-accent-700">
          {c.title}
        </Link>
      </h2>
      <p className="mt-1.5 line-clamp-4 flex-1 text-sm leading-6 text-ink-600">{c.summary}</p>
      <CatalogProgress course={c} locale={locale} />
      <div className="mt-4 flex flex-wrap items-center gap-3">
        <CourseCta course={c} locale={locale} />
        {labs && (
          <Link href={examHref(locale, c.id)} className={secondaryBtn}>
            <GraduationCap className="h-4 w-4" aria-hidden />
            {a.goToExam}
          </Link>
        )}
        <Link href={c.href} className="text-sm text-accent-700 hover:underline">
          {a.viewCourse}
        </Link>
      </div>
    </li>
  );
}

export function CatalogPage({ locale }: { locale: Locale }) {
  const a = ta(locale);
  const d = t(locale);
  const courses = getCourseViews(locale);
  return (
    <div className="mx-auto max-w-6xl px-4 py-12 sm:px-6 sm:py-16">
      <section className="max-w-3xl">
        <h1 className="text-3xl font-semibold tracking-tight text-ink-900 sm:text-4xl">{a.coursesTitle}</h1>
        <p className="mt-4 text-[17px] leading-7 text-ink-600">{d.allCoursesLead}</p>
      </section>

      <CertificationBand locale={locale} className="mt-8" />

      <ul className="mt-8 grid gap-4 md:grid-cols-2">
        {courses.map((c) => (
          <CourseCard key={c.id} c={c} locale={locale} />
        ))}
      </ul>

      <p className="mt-10 flex max-w-3xl items-start gap-2 rounded-[14px] border border-line bg-canvas px-4 py-3 text-sm leading-6 text-ink-600">
        <Library className="mt-0.5 h-4 w-4 shrink-0 text-ink-400" aria-hidden />
        <span>
          {a.theoryNoteBefore}
          <Link href={labsHref(locale)} className="font-medium text-accent-700 hover:underline">
            {a.theoryNoteLink}
          </Link>
          {a.theoryNoteAfter}
        </span>
      </p>
    </div>
  );
}

// ------------------------------------------------------------------- course

export { courseStaticParams };

export function courseMetadata(locale: Locale, id: string): Metadata {
  const c = getCourseView(locale, id);
  if (!c) return {};
  return {
    title: c.title,
    description: c.summary,
    alternates: { canonical: courseHref(locale, id), languages: languages((l) => courseHref(l, id)) },
    openGraph: { url: `${LEARN_URL}${courseHref(locale, id)}`, title: `${c.title} · Mymlflow Learning`, description: c.summary, locale: OG_LOCALE[locale] },
  };
}

function Breadcrumbs({ items }: { items: { href: string; label: string }[] }) {
  return (
    <nav aria-label="Breadcrumb" className="mb-4 flex flex-wrap items-center gap-1 text-xs text-ink-500">
      {items.map((it, i) => (
        <span key={it.href} className="inline-flex items-center gap-1">
          {i > 0 && <ChevronRight className="h-3 w-3" aria-hidden />}
          <Link href={it.href} className="hover:text-ink-900">
            {it.label}
          </Link>
        </span>
      ))}
    </nav>
  );
}

export function CoursePage({ locale, id }: { locale: Locale; id: string }) {
  const c = getCourseView(locale, id);
  if (!c) notFound();
  const a = ta(locale);
  const d = t(locale);
  const labs = c.product === 'labs';
  return (
    <div className="mx-auto max-w-6xl px-4 py-8 sm:px-6 sm:py-12">
      <Breadcrumbs
        items={[
          { href: productHref(locale, c.product), label: labs ? d.productLabsFull : d.productOfficeFull },
          { href: catalogHref(locale), label: a.courses },
        ]}
      />
      <section className="max-w-3xl">
        <h1 className="text-3xl font-semibold tracking-tight text-ink-900 sm:text-[2rem]">{c.title}</h1>
        <p className="mt-3 text-[17px] leading-7 text-ink-600">{c.summary}</p>
        <p className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-ink-500">
          <span className="rounded-md border border-line px-1.5 py-px">{d.level[c.level] ?? c.level}</span>
          <span className="inline-flex items-center gap-1">
            <Clock className="h-3 w-3" aria-hidden />
            {fmt(a.hours, { n: c.hours })}
          </span>
          <span>{fmt(a.modulesCount, { n: c.modules.length })}</span>
          <span>{fmt(a.stepsCount, { n: c.stepCount })}</span>
        </p>
        <div className="mt-5 flex flex-wrap items-center gap-3">
          <CourseCta course={c} locale={locale} />
          {labs ? (
            <>
              <Link href={examHref(locale, c.id)} className={secondaryBtn}>
                <GraduationCap className="h-4 w-4" aria-hidden />
                {a.goToExam}
              </Link>
              <a href={DEMO_URL} className={secondaryBtn}>
                <PlayCircle className="h-4 w-4" aria-hidden />
                {a.tryDemo}
              </a>
            </>
          ) : (
            <a href={OFFICE_URL} className={secondaryBtn}>
              <ExternalLink className="h-4 w-4" aria-hidden />
              {d.openOffice}
            </a>
          )}
        </div>
        {labs ? <p className="mt-2 text-xs text-ink-500">{a.demoNote}</p> : <p className="mt-2 text-xs text-ink-500">{d.officeNoCertificate}</p>}
      </section>

      <div className="mt-10 grid gap-6 lg:grid-cols-[minmax(0,1fr)_20rem]">
        <aside className="space-y-4 lg:order-2">
          {labs && <ExamCards course={c} locale={locale} />}
          <CourseProgressCard course={c} locale={locale} />
          <SignInPrompt locale={locale} />
        </aside>
        <div className="min-w-0 space-y-6 lg:order-1">
          {c.outcomes.length > 0 && (
            <section className={`${card} bg-canvas px-4 py-4 sm:px-5`}>
              <h2 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-ink-500">
                <Target className="h-3.5 w-3.5 text-accent-600" aria-hidden />
                {a.outcomes}
              </h2>
              <ul className="mt-2 grid gap-x-6 gap-y-1.5 text-sm leading-6 text-ink-700 sm:grid-cols-2">
                {c.outcomes.map((o) => (
                  <li key={o} className="flex items-start gap-2">
                    <CircleCheckBig className="mt-1 h-3.5 w-3.5 shrink-0 text-accent-600" aria-hidden />
                    {o}
                  </li>
                ))}
              </ul>
            </section>
          )}
          <section aria-labelledby="modules">
            <h2 id="modules" className="sr-only">
              {a.modules}
            </h2>
            <ModuleList course={c} locale={locale} />
          </section>
        </div>
      </div>
    </div>
  );
}

// --------------------------------------------------------------------- step

export function stepStaticParams() {
  return allCourseStepParams();
}

export function stepMetadata(locale: Locale, course: string, key: string): Metadata {
  const s = getStep(locale, course, key);
  const c = getCourseView(locale, course);
  if (!s || !c) return {};
  const langs: Record<string, string> = {};
  for (const l of LOCALES) if (hasStepTranslation(l, course, key)) langs[l] = stepHref(l, course, key);
  if (Object.keys(langs).length > 1) langs['x-default'] = stepHref('en', course, key);
  return {
    title: `${s.frontmatter.title} · ${c.title}`,
    description: s.frontmatter.description,
    alternates: {
      canonical: s.fallback ? stepHref('en', course, key) : stepHref(locale, course, key),
      languages: Object.keys(langs).length > 1 ? langs : undefined,
    },
    openGraph: {
      type: 'article',
      url: `${LEARN_URL}${stepHref(locale, course, key)}`,
      title: `${s.frontmatter.title} · Mymlflow Learning`,
      description: s.frontmatter.description,
      siteName: 'Mymlflow Learning',
      locale: OG_LOCALE[locale],
    },
    robots: s.fallback ? noindex : { index: true, follow: true },
  };
}

export function StepPage({ locale, course, stepKey }: { locale: Locale; course: string; stepKey: string }) {
  const c = getCourseView(locale, course);
  const s = getStep(locale, course, stepKey);
  if (!c || !s) notFound();
  const pos = stepPosition(c, stepKey);
  if (!pos) notFound();
  const a = ta(locale);
  const fm = s.frontmatter;
  const components = {
    ...createMdxComponents((href) => localizeHref(href, locale)),
    M,
    MathBlock,
    ...diagrams,
  };
  const theory = fm.theory.map((slug) => ({ slug, lesson: getLesson(locale, slug) })).filter((x) => x.lesson);
  const docs = fm.docs.filter((x) => DOCS[x]);

  return (
    <div className="mx-auto w-full max-w-[90rem] px-4 sm:px-6 lg:flex lg:gap-10">
      <CourseSidebar course={c} currentKey={stepKey} locale={locale} />
      <article className="min-w-0 max-w-3xl flex-1 py-8 lg:py-10">
        <Breadcrumbs
          items={[
            { href: productHref(locale, c.product), label: c.product === 'labs' ? t(locale).productLabsFull : t(locale).productOfficeFull },
            { href: c.href, label: c.title },
          ]}
        />
        <p className="text-xs font-medium text-accent-700">
          {fmt(a.moduleStep, { n: pos.module.index, s: pos.index, m: pos.module.steps.length })} &middot; {pos.module.title}
        </p>
        <h1 className="mt-1 text-3xl font-semibold tracking-tight text-ink-900 sm:text-[2rem]">{fm.title}</h1>
        {fm.description && <p className="mt-3 text-[17px] leading-7 text-ink-600">{fm.description}</p>}
        <p className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-ink-500">
          <KindBadge kind={fm.kind} locale={locale} />
          {fm.minutes > 0 && (
            <span className="inline-flex items-center gap-1">
              <Clock className="h-3 w-3" aria-hidden />
              {fmt(a.minutes, { n: fm.minutes })}
            </span>
          )}
        </p>

        {s.fallback && (
          <p className="mt-5 flex items-start gap-2 rounded-xl border border-line bg-canvas px-4 py-3 text-sm text-ink-600">
            <Languages className="mt-0.5 h-4 w-4 shrink-0 text-ink-400" aria-hidden />
            {a.notTranslated}
          </p>
        )}

        {fm.kind === 'app' && fm.app && (
          <div className="mt-5 flex flex-wrap gap-2">
            <a
              href={fm.app.product === 'office' ? officeLink(fm.app.path ?? '/') : appLink(fm.app.section ?? 'overview')}
              className={primaryBtn}
            >
              {fm.app.product === 'office' ? t(locale).openOffice : a.openInApp}
              <ExternalLink className="h-3.5 w-3.5" aria-hidden />
            </a>
            {fm.app.demo && fm.app.product !== 'office' && (
              <a href={DEMO_URL} className={secondaryBtn}>
                <PlayCircle className="h-4 w-4" aria-hidden />
                {a.tryDemo}
              </a>
            )}
          </div>
        )}

        <div className="mt-8" lang={s.locale}>
          <MdxContent source={s.body} components={components} />
        </div>

        {fm.checkpoint && (
          <section className="mt-8 flex items-start gap-3 rounded-[14px] border border-emerald-200 bg-emerald-50/50 p-4">
            <CircleCheckBig className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" aria-hidden />
            <div>
              <h2 className="text-sm font-semibold text-ink-900">{a.checkpoint}</h2>
              <p className="mt-1 text-sm leading-6 text-ink-700" lang={s.locale}>
                {fm.checkpoint}
              </p>
            </div>
          </section>
        )}

        {theory.length > 0 && (
          <section className="mt-8">
            <h2 className="flex items-center gap-2 text-sm font-semibold text-ink-900">
              <Library className="h-4 w-4 text-ink-400" aria-hidden />
              {a.theoryNext}
            </h2>
            <ul className="mt-2 grid gap-2 sm:grid-cols-2">
              {theory.map((x) => (
                <li key={x.slug}>
                  <Link
                    href={lessonHref(locale, x.slug)}
                    className="group flex items-center justify-between gap-2 rounded-lg border border-line px-3 py-2 text-sm text-ink-800 hover:border-accent-300"
                  >
                    {x.lesson?.frontmatter.title}
                    <ArrowRight className="h-3.5 w-3.5 shrink-0 text-ink-400 group-hover:text-accent-600" aria-hidden />
                  </Link>
                </li>
              ))}
            </ul>
          </section>
        )}

        {docs.length > 0 && (
          <section className="mt-6">
            <h2 className="flex items-center gap-2 text-sm font-semibold text-ink-900">
              <BookOpen className="h-4 w-4 text-ink-400" aria-hidden />
              {a.readDocs}
            </h2>
            <ul className="mt-2 grid gap-2 sm:grid-cols-2">
              {docs.map((x) => (
                <li key={x}>
                  <a
                    href={`${SITE_URL}${localePrefix(locale)}/docs/${x}/`}
                    className="group flex items-center justify-between gap-2 rounded-lg border border-line px-3 py-2 text-sm text-ink-800 hover:border-accent-300"
                  >
                    {DOCS[x].title[locale] ?? DOCS[x].title.en}
                    <ArrowRight className="h-3.5 w-3.5 shrink-0 text-ink-400 group-hover:text-accent-600" aria-hidden />
                  </a>
                </li>
              ))}
            </ul>
          </section>
        )}

        <div className="mt-8 border-t border-line pt-6">
          <StepDoneButton courseId={c.id} stepKey={stepKey} locale={locale} />
        </div>

        {pos.isLast && (
          <section className="mt-6 flex flex-col gap-3 rounded-[14px] border border-accent-200 bg-accent-50/50 p-5 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <h2 className="flex items-center gap-2 text-base font-semibold text-ink-900">
                <GraduationCap className="h-4 w-4 text-accent-600" aria-hidden />
                {a.lastStepTitle}
              </h2>
              <p className="mt-1 text-sm text-ink-600">{a.lastStepBody}</p>
            </div>
            <Link href={examHref(locale, c.id)} className={`${primaryBtn} shrink-0 self-start sm:self-auto`}>
              {a.goToExam}
              <ArrowRight className="h-4 w-4" aria-hidden />
            </Link>
          </section>
        )}

        {(pos.prev || pos.next) && (
          <nav className="mt-4 grid gap-3 sm:grid-cols-2" aria-label={`${a.previousStep} / ${a.nextStep}`}>
            {pos.prev ? (
              <Link href={pos.prev.href} className="rounded-xl border border-line p-3 transition-colors hover:border-accent-300">
                <span className="flex items-center gap-1 text-xs text-ink-500">
                  <ArrowLeft className="h-3 w-3" aria-hidden />
                  {a.previousStep}
                </span>
                <span className="mt-1 block text-sm font-medium text-ink-900">{pos.prev.title}</span>
              </Link>
            ) : (
              <span />
            )}
            {pos.next && (
              <Link href={pos.next.href} className="rounded-xl border border-line p-3 text-right transition-colors hover:border-accent-300">
                <span className="flex items-center justify-end gap-1 text-xs text-ink-500">
                  {a.nextStep}
                  <ArrowRight className="h-3 w-3" aria-hidden />
                </span>
                <span className="mt-1 block text-sm font-medium text-ink-900">{pos.next.title}</span>
              </Link>
            )}
          </nav>
        )}
      </article>
    </div>
  );
}

// --------------------------------------------------------------------- exam

/** Old address of the exam (/courses/<id>/exam/): still works, not indexed. */
export function examMetadata(locale: Locale, course: string): Metadata {
  if (!getCourseView(locale, course)) return {};
  const a = ta(locale);
  return { title: a.examTitle, description: a.examMetaDescription, robots: noindex, alternates: { canonical: examHref(locale, course) } };
}

/** The certification exam (/training/exam/, /capacitacion/examen/). */
export function certificationMetadata(locale: Locale): Metadata {
  const a = ta(locale);
  return {
    title: a.examTitle,
    description: a.examMetaDescription,
    alternates: { canonical: certificationHref(locale), languages: languages(certificationHref) },
    openGraph: {
      url: `${LEARN_URL}${certificationHref(locale)}`,
      title: `${a.examTitle} · Mymlflow Learning`,
      description: a.examMetaDescription,
      locale: OG_LOCALE[locale],
    },
  };
}

export function CertificationPage({ locale }: { locale: Locale }) {
  return <ExamPage locale={locale} course={CERTIFICATION_COURSE} />;
}

export function ExamPage({ locale, course }: { locale: Locale; course: string }) {
  const c = getCourseView(locale, course);
  if (!c) notFound();
  const lessonTitles: Record<string, string> = {};
  for (const m of getModules(locale)) for (const l of m.lessons) lessonTitles[l.slug] = l.title;
  return <ExamClient course={c} locale={locale} lessonTitles={lessonTitles} />;
}

// ------------------------------------------------- sign-in, certificates, verify

export function signinMetadata(locale: Locale): Metadata {
  return { title: ta(locale).signinMetaTitle, robots: noindex, alternates: { canonical: signinHref(locale) } };
}

export function SigninPage({ locale }: { locale: Locale }) {
  return <SignInLanding locale={locale} />;
}

export function certificatesMetadata(locale: Locale): Metadata {
  const a = ta(locale);
  return { title: a.certificatesTitle, description: a.certificatesMetaDescription, robots: noindex, alternates: { canonical: certificatesHref(locale) } };
}

export function CertificatesPage({ locale }: { locale: Locale }) {
  return <CertificatesClient locale={locale} />;
}

export function verifyMetadata(locale: Locale): Metadata {
  const a = ta(locale);
  const href = (l: Locale) => verifyHref(l);
  return {
    title: a.verifyTitle,
    description: a.verifyMetaDescription,
    robots: noindex,
    alternates: { canonical: href(locale), languages: languages(href) },
    openGraph: { url: `${LEARN_URL}${href(locale)}`, title: `${a.verifyTitle} · Mymlflow Learning`, description: a.verifyMetaDescription, locale: OG_LOCALE[locale] },
  };
}

export function VerifyPage({ locale }: { locale: Locale }) {
  return <VerifyClient locale={locale} />;
}
