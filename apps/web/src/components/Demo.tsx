/**
 * Temporary demo accounts (`POST /auth/demo`, server `pycaret_server/demo.py`).
 *
 * - `DemoStart`: the "Try the demo" button on the sign-in / sign-up pages.
 *   Nothing is created until the visitor clicks; `?demo=1` (the landing
 *   site's link) only makes the offer prominent.
 * - `DemoBanner`: persistent strip in the app shell for demo users, with the
 *   time left computed from the server's `demo_expires_at`.
 * - `DemoEnded`: what /login shows after the API answered `demo_expired`.
 */

import { useEffect, useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Link, useNavigate } from 'react-router-dom';
import { Trans, useTranslation } from 'react-i18next';
import { Clock, Mail, PlayCircle, Sparkles } from 'lucide-react';
import { authApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import type { DemoSession, User } from '@/api/types';
import { useAuthStore } from '@/state/auth';
import { SALES_MAILTO } from '@/config';

/** `detail.code` of the 409 a network gets once it has used its demo. */
export const DEMO_ALREADY_USED_CODE = 'demo_already_used';

function errorDetail(err: unknown): { code?: string; message?: string } | null {
  const detail = (err as { response?: { data?: { detail?: unknown } } } | null)?.response?.data
    ?.detail;
  return detail && typeof detail === 'object' ? (detail as { code?: string; message?: string }) : null;
}

/** Where a new demo lands: its seeded pipeline, else the project, else the workspace. */
export function demoLandingPath(s: DemoSession): string {
  const { workspace_id: ws, project_id: project, pipeline_spec_id: spec } = s.demo;
  if (project && spec) return `/workspaces/${ws}/projects/${project}/pipeline-studio/${spec}`;
  if (project) return `/workspaces/${ws}/projects/${project}`;
  return `/workspaces/${ws}`;
}

/** Parse a server timestamp; a value without a zone is UTC. */
function parseUtc(iso: string): number {
  return Date.parse(/[zZ]|[+-]\d\d:?\d\d$/.test(iso) ? iso : `${iso}Z`);
}

const LINK = 'text-accent-700 underline hover:no-underline dark:text-accent-400';

/** "Contact sales" (+ "Create account" when public sign-up is open). */
function DemoCtas({ allowSignup }: { allowSignup: boolean }) {
  const { t } = useTranslation('auth');
  return (
    <div className="flex flex-wrap gap-2">
      <a href={SALES_MAILTO} className="btn-accent">
        <Mail size={15} aria-hidden />
        {t('demo.contactSales')}
      </a>
      {allowSignup && (
        <Link to="/signup" className="btn-secondary">
          {t('demo.createAccount')}
        </Link>
      )}
    </div>
  );
}

export function DemoStart({
  featured = false,
  allowSignup,
}: {
  /** Prominent card (the landing site's `?demo=1` link) instead of a secondary button. */
  featured?: boolean;
  allowSignup: boolean;
}) {
  const { t } = useTranslation('auth');
  const nav = useNavigate();
  const setTokens = useAuthStore((s) => s.setTokens);
  const start = useMutation({
    mutationFn: authApi.startDemo,
    onSuccess: (session) => {
      setTokens(session);
      nav(demoLandingPath(session), { replace: true });
    },
  });
  const detail = errorDetail(start.error);
  const used = detail?.code === DEMO_ALREADY_USED_CODE;

  const button = (
    <button
      type="button"
      className={featured ? 'btn-accent w-full' : 'btn-secondary w-full'}
      disabled={start.isPending}
      onClick={() => start.mutate()}
    >
      <PlayCircle size={16} aria-hidden />
      {start.isPending ? t('demo.starting') : t('demo.try')}
    </button>
  );

  return (
    <section
      aria-label={t('demo.try')}
      className={
        featured
          ? 'card mb-6 space-y-4 border-accent-200 dark:border-accent-800'
          : 'space-y-3'
      }
    >
      {featured && (
        <div className="flex items-start gap-3">
          <span className="mt-0.5 inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-[9px] bg-accent-50 text-accent-700 dark:bg-accent-950 dark:text-accent-300">
            <Sparkles size={16} aria-hidden />
          </span>
          <div>
            <h2 className="text-base font-semibold text-ink-900 dark:text-ink-50">
              {t('demo.featuredTitle')}
            </h2>
            <p className="mt-1 text-sm muted">{t('demo.featuredBody')}</p>
          </div>
        </div>
      )}
      {used ? (
        <div role="alert" className="space-y-3 rounded-lg border border-[#ececef] bg-white p-3 text-sm text-ink-700 dark:border-ink-800 dark:bg-ink-900 dark:text-ink-200">
          <p>{detail?.message || t('demo.alreadyUsed')}</p>
          <DemoCtas allowSignup={allowSignup} />
        </div>
      ) : (
        <>
          {button}
          {start.error && (
            <p role="alert" className="error">
              {errorMessage(start.error)}
            </p>
          )}
          <p className="text-xs muted">
            <Trans
              t={t}
              i18nKey="demo.terms"
              components={{
                terms: <Link to="/legal/terms" target="_blank" className={LINK} />,
                privacy: <Link to="/legal/privacy" target="_blank" className={LINK} />,
              }}
            />
          </p>
        </>
      )}
    </section>
  );
}

/** Re-render every `ms` so a countdown stays current. */
function useNow(ms: number): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), ms);
    return () => window.clearInterval(id);
  }, [ms]);
  return now;
}

export function DemoBanner({ user }: { user: User | null | undefined }) {
  const { t } = useTranslation('auth');
  const now = useNow(60_000);
  if (!user?.is_demo || !user.demo_expires_at) return null;
  const left = parseUtc(user.demo_expires_at) - now;
  let status: string;
  if (!Number.isFinite(left) || left <= 0) status = t('demo.bannerExpired');
  else if (left < 3_600_000) status = t('demo.bannerMinutes', { count: Math.ceil(left / 60_000) });
  else status = t('demo.bannerHours', { count: Math.floor(left / 3_600_000) });
  return (
    <div
      role="status"
      className="flex flex-wrap items-center gap-x-2 gap-y-1 border-b border-accent-200 bg-accent-50 px-4 py-2 text-sm text-accent-900 dark:border-accent-800 dark:bg-accent-950 dark:text-accent-100 sm:px-6"
    >
      <Clock size={15} aria-hidden className="shrink-0" />
      <span className="font-medium">{status}</span>
      <a href={SALES_MAILTO} className="underline hover:no-underline">
        {t('demo.bannerCta')}
      </a>
    </div>
  );
}

export function DemoEnded({ allowSignup }: { allowSignup: boolean }) {
  const { t } = useTranslation('auth');
  return (
    <div role="alert" className="card space-y-4">
      <div className="flex items-start gap-3">
        <span className="mt-0.5 inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-[9px] bg-accent-50 text-accent-700 dark:bg-accent-950 dark:text-accent-300">
          <Clock size={16} aria-hidden />
        </span>
        <div>
          <h2 className="text-base font-semibold text-ink-900 dark:text-ink-50">
            {t('demo.endedTitle')}
          </h2>
          <p className="mt-1 text-sm muted">{t('demo.endedBody')}</p>
        </div>
      </div>
      <DemoCtas allowSignup={allowSignup} />
      <button
        type="button"
        className={`text-sm ${LINK}`}
        onClick={() => useAuthStore.setState({ sessionEnd: null })}
      >
        {t('demo.endedSignIn')}
      </button>
    </div>
  );
}
