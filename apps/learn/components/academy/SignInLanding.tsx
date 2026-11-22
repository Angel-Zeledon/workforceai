'use client';

/**
 * Magic-link landing (`/courses/signin/#token=...`). The token sits in the
 * fragment so it never reaches a server log; it is scrubbed from the address
 * bar at once, exchanged once for a session, local progress is uploaded and
 * the learner goes back to where they asked for the link.
 */
import { useRouter } from 'next/navigation';
import { useCallback, useEffect, useRef, useState } from 'react';
import { CircleCheck, LoaderCircle, MailWarning, WifiOff } from 'lucide-react';

import { api, isAcademyError, loadSession, openSignIn, saveSession, takeReturnPath, uploadLocalProgress, type Session } from '@/lib/academy';
import { ta } from '@/lib/academy-i18n';
import { catalogHref } from '@/lib/course-links';
import type { Locale } from '@/lib/i18n';

type State = 'working' | 'done' | 'invalid' | 'missing' | 'network' | 'error';

export function SignInLanding({ locale }: { locale: Locale }) {
  const a = ta(locale);
  const router = useRouter();
  const [state, setState] = useState<State>('working');
  const started = useRef(false);
  const tokenRef = useRef<string | null>(null);

  const leave = useCallback(() => {
    router.replace(takeReturnPath() ?? catalogHref(locale));
  }, [router, locale]);

  const verify = useCallback(async () => {
    const token = tokenRef.current;
    if (!token) return;
    setState('working');
    try {
      const s = await api<Session>('/auth/verify', { method: 'POST', json: { token } });
      tokenRef.current = null;
      saveSession(s);
      setState('done');
      try {
        await uploadLocalProgress();
      } catch {
        // progress stays local and is retried on the next course page
      }
      leave();
    } catch (e) {
      if (isAcademyError(e) && e.status === 0) setState('network');
      else if (isAcademyError(e) && (e.status === 400 || e.code === 'invalid_link')) {
        tokenRef.current = null;
        setState('invalid');
      } else setState('error');
    }
  }, [leave]);

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    const hash = window.location.hash.replace(/^#/, '');
    const token = new URLSearchParams(hash).get('token');
    if (hash) window.history.replaceState(null, '', `${window.location.pathname}${window.location.search}`);
    if (!token) {
      if (loadSession()) leave();
      else setState('missing');
      return;
    }
    tokenRef.current = token;
    void verify();
  }, [verify, leave]);

  const box = 'mx-auto max-w-md rounded-[14px] border border-line bg-surface p-6 text-center';
  const btn =
    'mt-5 inline-flex items-center gap-1.5 rounded-[9px] bg-accent-600 px-4 py-2 text-sm font-medium text-white hover:bg-accent-700';

  return (
    <div className="px-4 py-16 sm:px-6 sm:py-24">
      {(state === 'working' || state === 'done') && (
        <div className={box} aria-live="polite">
          {state === 'working' ? (
            <LoaderCircle className="mx-auto h-6 w-6 animate-spin text-accent-600" aria-hidden />
          ) : (
            <CircleCheck className="mx-auto h-6 w-6 text-emerald-600" aria-hidden />
          )}
          <h1 className="mt-3 text-lg font-semibold text-ink-900">{state === 'working' ? a.signingIn : a.signedIn}</h1>
        </div>
      )}
      {(state === 'invalid' || state === 'missing') && (
        <div className={box}>
          <MailWarning className="mx-auto h-6 w-6 text-amber-600" aria-hidden />
          <h1 className="mt-3 text-lg font-semibold text-ink-900">{state === 'invalid' ? a.invalidLink : a.noToken}</h1>
          <p className="mt-2 text-sm leading-6 text-ink-600">{state === 'invalid' ? a.invalidLinkBody : a.noTokenBody}</p>
          <button type="button" className={btn} onClick={() => openSignIn('signin')}>
            {a.requestNewLink}
          </button>
        </div>
      )}
      {(state === 'network' || state === 'error') && (
        <div className={box}>
          <WifiOff className="mx-auto h-6 w-6 text-ink-400" aria-hidden />
          <h1 className="mt-3 text-lg font-semibold text-ink-900">{a.networkTitle}</h1>
          <p className="mt-2 text-sm leading-6 text-ink-600">{state === 'network' ? a.errorNetwork : a.errorGeneric}</p>
          {tokenRef.current ? (
            <button type="button" className={btn} onClick={() => void verify()}>
              {a.tryAgain}
            </button>
          ) : (
            <button type="button" className={btn} onClick={() => openSignIn('signin')}>
              {a.requestNewLink}
            </button>
          )}
        </div>
      )}
    </div>
  );
}
