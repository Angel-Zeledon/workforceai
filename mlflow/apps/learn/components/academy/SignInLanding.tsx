'use client';

/**
 * `/courses/signin/`: kept so old links do not 404. Shows the email-code form
 * and, once signed in, goes to the certificates page.
 */
import { useRouter } from 'next/navigation';
import { useEffect } from 'react';

import { EmailCodeForm } from '@/components/academy/EmailCodeForm';
import { useAcademySession } from '@/lib/academy';
import { ta } from '@/lib/academy-i18n';
import { certificatesHref } from '@/lib/course-links';
import type { Locale } from '@/lib/i18n';

export function SignInLanding({ locale }: { locale: Locale }) {
  const a = ta(locale);
  const router = useRouter();
  const { session } = useAcademySession();

  useEffect(() => {
    if (session) router.replace(certificatesHref(locale));
  }, [session, router, locale]);

  return (
    <div className="px-4 py-12 sm:px-6 sm:py-16">
      <div className="mx-auto max-w-md rounded-[14px] border border-line bg-surface p-6">
        <h1 className="text-lg font-semibold text-ink-900">{a.dialogSignup}</h1>
        <p className="mb-4 mt-1 text-sm leading-6 text-ink-600">{a.noPassword}</p>
        <EmailCodeForm locale={locale} />
      </div>
    </div>
  );
}
