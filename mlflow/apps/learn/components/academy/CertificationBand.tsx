/**
 * "The Mymlflow user certification": what the exam is and a button straight to
 * it. Shown on the home, the course catalog and the course page. Nothing here
 * depends on course progress: modules are only for studying.
 */
import Link from 'next/link';
import { ArrowRight, Award, CircleCheckBig, ShieldCheck } from 'lucide-react';

import { ta } from '@/lib/academy-i18n';
import { certificationHref, EXAM_FACTS, verifyHref } from '@/lib/course-links';
import { fmt, t, type Locale } from '@/lib/i18n';

export function CertificationBand({ locale, className = '' }: { locale: Locale; className?: string }) {
  const a = ta(locale);
  const d = t(locale);
  return (
    <section
      id="certification"
      aria-labelledby="certification-title"
      className={`rounded-[14px] border border-accent-200 bg-accent-50/50 p-5 sm:p-6 ${className}`}
    >
      <h2 id="certification-title" className="flex items-center gap-2.5 text-lg font-semibold text-ink-900">
        <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-surface text-accent-600 shadow-sm">
          <Award className="h-5 w-5" aria-hidden />
        </span>
        {a.certTitleHome}
      </h2>
      <ul className="mt-4 grid gap-x-8 gap-y-2 text-sm leading-6 text-ink-700 md:grid-cols-2">
        {a.certPoints.map((p) => (
          <li key={p} className="flex items-start gap-2">
            <CircleCheckBig className="mt-1 h-3.5 w-3.5 shrink-0 text-accent-600" aria-hidden />
            {fmt(p, EXAM_FACTS)}
          </li>
        ))}
      </ul>
      <div className="mt-5 flex flex-wrap items-center gap-x-5 gap-y-3">
        <Link
          href={certificationHref(locale)}
          className="inline-flex items-center gap-1.5 rounded-[9px] bg-accent-600 px-4 py-2 text-sm font-medium text-white hover:bg-accent-700"
        >
          {a.goToExam}
          <ArrowRight className="h-4 w-4" aria-hidden />
        </Link>
        <Link href={verifyHref(locale)} className="inline-flex items-center gap-1.5 text-sm text-accent-700 hover:underline">
          <ShieldCheck className="h-4 w-4" aria-hidden />
          {d.verifyCertificate}
        </Link>
      </div>
    </section>
  );
}
