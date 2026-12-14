'use client';

/** The learner's certificates: course, name, date, score, code and actions. */
import Link from 'next/link';
import { useEffect, useState } from 'react';
import { Award, LoaderCircle } from 'lucide-react';

import { CertificateActions } from '@/components/academy/CertificateActions';
import { EmailCodeForm } from '@/components/academy/EmailCodeForm';
import { api, formatDate, isAcademyError, percent, useAcademySession, type Certificate } from '@/lib/academy';
import { ta } from '@/lib/academy-i18n';
import { certificationHref } from '@/lib/course-links';
import { fmt, type Locale } from '@/lib/i18n';

export function CertificatesClient({ locale }: { locale: Locale }) {
  const a = ta(locale);
  const { session, ready } = useAcademySession();
  const token = session?.token ?? null;
  const [certs, setCerts] = useState<Certificate[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setCerts(null);
    setError(null);
    if (!token) return;
    let alive = true;
    api<{ certificates: Certificate[] }>('/me/certificates')
      .then((r) => {
        if (alive) setCerts(r?.certificates ?? []);
      })
      .catch((e) => {
        if (alive && !(isAcademyError(e) && e.status === 401)) setError(isAcademyError(e) && e.status === 0 ? a.errorNetwork : a.errorGeneric);
      });
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token]);

  return (
    <div className="mx-auto max-w-3xl px-4 py-10 sm:px-6 sm:py-14">
      <h1 className="text-3xl font-semibold tracking-tight text-ink-900">{a.certificatesTitle}</h1>
      <div className="mt-6 space-y-4">
        {ready && !token && (
          <section className="max-w-md rounded-[14px] border border-line bg-surface p-5">
            <p className="mb-4 text-sm leading-6 text-ink-700">{a.certificatesSignedOut}</p>
            <EmailCodeForm locale={locale} />
          </section>
        )}
        {token && !certs && !error && (
          <p className="flex items-center gap-2 text-sm text-ink-500">
            <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden />
            {a.loading}
          </p>
        )}
        {error && (
          <p role="alert" className="rounded-[9px] border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
            {error}
          </p>
        )}
        {certs && certs.length === 0 && (
          <div className="rounded-[14px] border border-dashed border-ink-300 p-6 text-center">
            <Award className="mx-auto h-6 w-6 text-ink-300" aria-hidden />
            <p className="mt-2 text-sm text-ink-600">{a.certificatesEmpty}</p>
            <Link
              href={certificationHref(locale)}
              className="mt-4 inline-flex items-center gap-1.5 rounded-[9px] bg-accent-600 px-4 py-2 text-sm font-medium text-white hover:bg-accent-700"
            >
              {a.goToExam}
            </Link>
          </div>
        )}
        {certs && certs.length > 0 && (
          <ul className="space-y-4">
            {certs.map((c) => (
              <li key={c.code} className="rounded-[14px] border border-line bg-surface p-5">
                <div className="flex items-start gap-3">
                  <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-emerald-50 text-emerald-600">
                    <Award className="h-5 w-5" aria-hidden />
                  </span>
                  <div className="min-w-0">
                    <h2 className="text-base font-semibold text-ink-900">{c.course_title[locale] ?? c.course_title.en}</h2>
                    <p className="mt-0.5 text-sm text-ink-700">{c.name}</p>
                    <p className="mt-1 flex flex-wrap gap-x-3 gap-y-0.5 text-xs text-ink-500">
                      <span>{fmt(a.issuedOn, { date: formatDate(c.issued_at, locale) })}</span>
                      <span>{fmt(a.scoreLabel, { n: percent(c.score) })}</span>
                      <span>
                        {a.code}: <span className="font-mono text-ink-800">{c.code}</span>
                      </span>
                    </p>
                  </div>
                </div>
                <div className="mt-4">
                  <CertificateActions code={c.code} locale={locale} />
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
