'use client';

/**
 * `/courses/signin/`: kept so old links do not 404. Sign-in is a 6-digit code
 * in a dialog now (no magic link), so this page just opens it, or sends a
 * verified learner back to the catalog.
 */
import { useRouter } from 'next/navigation';
import { useEffect } from 'react';
import { UserRound } from 'lucide-react';

import { loadSession, openSignIn, takeReturnPath } from '@/lib/academy';
import { ta } from '@/lib/academy-i18n';
import { catalogHref } from '@/lib/course-links';
import type { Locale } from '@/lib/i18n';

export function SignInLanding({ locale }: { locale: Locale }) {
  const a = ta(locale);
  const router = useRouter();

  useEffect(() => {
    if (loadSession()) router.replace(takeReturnPath() ?? catalogHref(locale));
    else openSignIn();
  }, [router, locale]);

  return (
    <div className="px-4 py-16 sm:px-6 sm:py-24">
      <div className="mx-auto max-w-md rounded-[14px] border border-line bg-surface p-6 text-center">
        <UserRound className="mx-auto h-6 w-6 text-accent-600" aria-hidden />
        <h1 className="mt-3 text-lg font-semibold text-ink-900">{a.dialogSignup}</h1>
        <p className="mt-2 text-sm leading-6 text-ink-600">{a.noPassword}</p>
        <button
          type="button"
          className="mt-5 inline-flex items-center gap-1.5 rounded-[9px] bg-accent-600 px-4 py-2 text-sm font-medium text-white hover:bg-accent-700"
          onClick={() => openSignIn()}
        >
          {a.signIn}
        </button>
      </div>
    </div>
  );
}
