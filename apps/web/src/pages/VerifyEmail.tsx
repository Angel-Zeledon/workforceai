import { HelpTip } from '@/components/ui/HelpTip';
import { useEffect, useRef, useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import axios from 'axios';
import { CircleAlert, MailCheck } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { authApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { signOut } from '@/state/session';
import { FullPageLoader, FullPageMessage } from '@/components/FullPageState';

/** Seconds the resend button waits after a send (the server also limits per email). */
export const RESEND_COOLDOWN_SECONDS = 60;

function retryAfterSeconds(err: unknown): number | null {
  if (!axios.isAxiosError(err) || err.response?.status !== 429) return null;
  const raw = Number(err.response.headers?.['retry-after']);
  return Number.isFinite(raw) && raw > 0 ? Math.ceil(raw) : RESEND_COOLDOWN_SECONDS;
}

/** Countdown in whole seconds; `start(n)` restarts it. */
function useCooldown(): [number, (seconds: number) => void] {
  const [left, setLeft] = useState(0);
  useEffect(() => {
    if (left <= 0) return undefined;
    const id = window.setTimeout(() => setLeft((s) => Math.max(0, s - 1)), 1000);
    return () => window.clearTimeout(id);
  }, [left]);
  return [left, setLeft];
}

/** Resend button with a cooldown after every send (and after a 429). */
function ResendButton({ className = 'btn-secondary' }: { className?: string }) {
  const { t } = useTranslation('auth');
  const [left, start] = useCooldown();
  const resend = useMutation({
    mutationFn: authApi.resendVerification,
    onSuccess: () => start(RESEND_COOLDOWN_SECONDS),
    onError: (err) => {
      const wait = retryAfterSeconds(err);
      if (wait) start(wait);
    },
  });
  const limited = resend.isError && retryAfterSeconds(resend.error) !== null;
  return (
    <div className="space-y-2">
      <button
        type="button"
        className={`${className} w-full`}
        disabled={resend.isPending || left > 0}
        onClick={() => resend.mutate()}
      >
        {resend.isPending
          ? t('verify.resending')
          : left > 0
            ? t('verify.resendIn', { seconds: left })
            : t('verify.resend')}
      </button>
      {resend.isSuccess && (
        <p role="status" className="text-xs text-ink-600 dark:text-ink-300">
          {t('verify.resent')}
        </p>
      )}
      {resend.isError && !limited && (
        <p role="alert" className="error text-xs">
          {errorMessage(resend.error)}
        </p>
      )}
    </div>
  );
}

/**
 * The gate screen for a signed-in user whose email is not verified yet:
 * nothing else of the app renders (the API would answer 403 anyway).
 */
export function VerifyEmailPending({ email }: { email: string }) {
  const { t } = useTranslation('auth');
  const qc = useQueryClient();
  return (
    <FullPageMessage
      icon={<MailCheck size={20} aria-hidden />}
      title={t('verify.checkTitle')}
      body={
        <>
          <span className="block">{t('verify.checkBody', { email })}</span>
          <span className="mt-2 block text-xs">{t('verify.checkHint')} <HelpTip id="account.verifyLink" /></span>
        </>
      }
    >
      <div className="flex w-full flex-col gap-2">
        <ResendButton />
        <button
          type="button"
          className="btn-accent w-full"
          onClick={() => void qc.invalidateQueries({ queryKey: ['auth', 'me'] })}
        >
          {t('verify.iVerified')}
        </button>
        <button type="button" className="btn-ghost w-full" onClick={() => void signOut()}>
          {t('verify.signOut')}
        </button>
      </div>
    </FullPageMessage>
  );
}

/** Shown after a sign-up the browser could not sign in to (no session to gate). */
export function CheckInbox() {
  const { t } = useTranslation('auth');
  return (
    <FullPageMessage
      icon={<MailCheck size={20} aria-hidden />}
      title={t('verify.checkTitle')}
      body={
        <>
          <span className="block">{t('verify.checkBodyAnon')}</span>
          <span className="mt-2 block text-xs">{t('verify.checkHint')} <HelpTip id="account.verifyLink" /></span>
        </>
      }
    >
      <Link to="/login" className="btn-accent w-full">
        {t('verify.signIn')}
      </Link>
    </FullPageMessage>
  );
}

/**
 * `/verify-email?token=…`, behind `<AuthGate>`: a signed-out visitor signs
 * in first and comes back here with the token. The token is redeemed once
 * (StrictMode-safe), scrubbed from the address bar, and the user lands in
 * the app.
 */
export function VerifyEmail() {
  const { t } = useTranslation('auth');
  const nav = useNavigate();
  const qc = useQueryClient();
  const [params] = useSearchParams();
  const [token] = useState(() => params.get('token') ?? '');
  const started = useRef(false);
  const verify = useMutation({
    mutationFn: () => authApi.verifyEmail(token),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ['auth', 'me'] });
      nav('/', { replace: true });
    },
  });

  useEffect(() => {
    if (!token || started.current) return;
    started.current = true;
    window.history.replaceState(window.history.state, '', window.location.pathname);
    verify.mutate();
  }, [token, verify]);

  if (!token) {
    return (
      <FullPageMessage
        role="alert"
        icon={<CircleAlert size={20} aria-hidden />}
        title={t('verify.missingTitle')}
        body={t('verify.missingBody')}
      >
        <Link to="/" className="btn-accent w-full">
          {t('verify.openApp')}
        </Link>
      </FullPageMessage>
    );
  }

  if (verify.isError) {
    return (
      <FullPageMessage
        role="alert"
        icon={<CircleAlert size={20} aria-hidden />}
        title={t('verify.invalidTitle')}
        body={t('verify.invalidBody')}
      >
        <div className="flex w-full flex-col gap-2">
          <ResendButton className="btn-accent" />
          <Link to="/" className="btn-ghost w-full">
            {t('verify.openApp')}
          </Link>
        </div>
      </FullPageMessage>
    );
  }

  return <FullPageLoader label={t('verify.verifying')} />;
}
