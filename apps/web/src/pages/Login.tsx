import { HelpLabel } from '@/components/ui/HelpLabel';
import { HelpTip } from '@/components/ui/HelpTip';
import { useEffect, useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { ArrowLeft, Building2, CircleAlert, Info } from 'lucide-react';
import { authApi, ssoApi } from '@/api/endpoints';
import type { TokenPair } from '@/api/types';
import { errorMessage } from '@/api/client';
import { useAuthStore } from '@/state/auth';
import { returnPath } from '@/state/sessionRouting';
import { NetworkAnimation } from '@/components/NetworkAnimation';
import { DemoEnded, DemoStart } from '@/components/Demo';
import { GoogleButton, GoogleError } from '@/components/GoogleButton';
import { LegalFooter } from '@/legal/LegalFooter';
import { BrandMark } from '@/components/BrandMark';
import { PasswordInput } from '@/components/PasswordInput';
import { APP_NAME, SITE_HOST, SITE_URL } from '@/config';
import { MfaChallenge } from '@/components/auth/MfaChallenge';
import { PasskeyButton } from '@/components/auth/PasskeyButton';
import { mfaChallengeFrom, type MfaChallengeData, type MfaRestartCode } from '@/components/auth/mfaChallenge.helpers';

/** Split-layout shell shared by Login and Signup. */
export function AuthShell({ children }: { children: React.ReactNode }) {
  const { t } = useTranslation('auth');
  return (
    <div className="flex min-h-screen bg-[#f7f7f8] dark:bg-ink-950">
      <aside
        className="relative hidden w-[45%] max-w-[640px] overflow-hidden text-white min-[900px]:block"
        style={{ background: 'linear-gradient(135deg, #2563eb, #06b6d4)' }}
      >
        <NetworkAnimation />
        <div className="relative z-10 flex h-full flex-col justify-end p-12">
          <BrandMark size={64} className="mb-5" aria-hidden />
          <h2 className="text-4xl font-semibold tracking-tight">
            <a href={SITE_URL} className="hover:underline focus-visible:underline">
              {APP_NAME}
            </a>
          </h2>
          <p className="mt-2 text-lg text-white/90">{t('shell.tagline')}</p>
        </div>
      </aside>
      <main className="flex flex-1 flex-col items-center justify-center px-4 py-10">
        <div className="w-full max-w-form">
          <BrandMark size={40} className="mb-5 min-[900px]:hidden" aria-hidden />
          <a
            href={SITE_URL}
            className="mb-6 flex w-fit items-center gap-1.5 text-sm text-ink-500 hover:text-ink-900 dark:text-ink-400 dark:hover:text-ink-50"
          >
            <ArrowLeft size={14} aria-hidden />
            {t('shell.backToSite', { site: SITE_HOST })}
          </a>
          {children}
        </div>
        <LegalFooter className="mt-8" />
      </main>
    </div>
  );
}

export function Login() {
  const nav = useNavigate();
  const loc = useLocation();
  const setTokens = useAuthStore((s) => s.setTokens);
  const { t } = useTranslation('auth');
  // Why the previous session ended (expired / another tab), if it did.
  const sessionEnd = useAuthStore((s) => s.sessionEnd);

  const config = useQuery({
    queryKey: ['auth', 'config'],
    queryFn: authApi.config,
    retry: false,
  });

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  // The landing site links here with ?demo=1: offer the demo up front (it
  // still starts only on a click).
  const demoRequested = new URLSearchParams(loc.search).get('demo') === '1';
  const demoEnabled = !!config.data?.demo_enabled;
  const allowSignup = !!config.data?.allow_public_signup;
  const googleEnabled = !!config.data?.google_enabled;
  const googleError = new URLSearchParams(loc.search).get('google_error');
  const ssoError = new URLSearchParams(loc.search).get('sso_error');
  // Back from the identity provider's single logout.
  const signedOutSso = new URLSearchParams(loc.search).get('signed_out') === '1';

  // Single sign-on is routed by the email's domain: once the address looks complete,
  // ask whether its organization signs in through its own identity provider.
  const ssoOn = !!config.data?.sso_enabled;
  const [typed, setTyped] = useState('');
  const [usePassword, setUsePassword] = useState(false);
  useEffect(() => {
    const id = window.setTimeout(() => setTyped(email.trim()), 400);
    return () => window.clearTimeout(id);
  }, [email]);
  const looksLikeEmail = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(typed);
  const discover = useQuery({
    queryKey: ['auth', 'sso-discover', typed],
    queryFn: () => ssoApi.discover(typed),
    enabled: ssoOn && looksLikeEmail,
    retry: false,
    staleTime: 60_000,
  });
  const viaSso = ssoOn && looksLikeEmail && typed === email.trim() && !!discover.data?.sso;
  const ssoActive = viaSso && !usePassword;

  // Second step when the account has two-factor authentication (401 `mfa_required`).
  const [challenge, setChallenge] = useState<MfaChallengeData | null>(null);
  const [mfaRestart, setMfaRestart] = useState<MfaRestartCode | null>(null);
  const finish = (pair: TokenPair) => {
    setTokens(pair);
    // Back to the page that sent us here (path + query + hash), else home.
    nav(returnPath(loc.state) ?? '/', { replace: true });
  };

  const login = useMutation({
    mutationFn: () => authApi.login({ email, password }),
    onMutate: () => setMfaRestart(null),
    onSuccess: finish,
    onError: (err) => {
      const next = mfaChallengeFrom(err);
      if (next) setChallenge(next);
    },
  });
  const loginError = login.error && !mfaChallengeFrom(login.error) ? login.error : null;

  if (sessionEnd === 'demoExpired') {
    return (
      <AuthShell>
        <DemoEnded allowSignup={allowSignup} />
      </AuthShell>
    );
  }

  if (challenge) {
    return (
      <AuthShell>
        <MfaChallenge
          mfaToken={challenge.mfaToken}
          methods={challenge.methods}
          onSuccess={finish}
          onRestart={(code) => {
            setChallenge(null);
            setPassword('');
            login.reset();
            setMfaRestart(code);
          }}
        />
        <p className="mt-5 text-center text-sm">
          <button
            type="button"
            className="text-accent-700 underline hover:no-underline dark:text-accent-400"
            onClick={() => {
              setChallenge(null);
              setPassword('');
              login.reset();
            }}
          >
            {t('mfa.backToSignIn')}
          </button>
        </p>
      </AuthShell>
    );
  }

  return (
    <AuthShell>
      {demoEnabled && demoRequested && <DemoStart featured allowSignup={allowSignup} />}
      <header className="mb-8">
        <h1 className="h-page">{t('login.title')}</h1>
        <p className="mt-2 text-sm muted">{t('login.welcome')}</p>
      </header>
      {(sessionEnd === 'expired' || sessionEnd === 'remote') && (
        <div
          role="status"
          className="mb-5 flex items-start gap-2 rounded-lg border border-accent-200 bg-accent-50 px-3 py-2.5 text-sm text-accent-900 dark:border-accent-800 dark:bg-accent-950 dark:text-accent-100"
        >
          <Info size={16} aria-hidden className="mt-0.5 shrink-0" />
          <span>{sessionEnd === 'expired' ? t('login.expired') : t('login.signedOutElsewhere')}</span>
        </div>
      )}
      {mfaRestart && (
        <div
          role="alert"
          className="mb-5 flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2.5 text-sm text-amber-900 dark:border-amber-900 dark:bg-amber-950 dark:text-amber-100"
        >
          <Info size={16} aria-hidden className="mt-0.5 shrink-0" />
          <span>{t(`mfa.restart.${mfaRestart}`)}</span>
        </div>
      )}
      {signedOutSso && !ssoError && (
        <div
          role="status"
          className="mb-5 flex items-start gap-2 rounded-lg border border-accent-200 bg-accent-50 px-3 py-2.5 text-sm text-accent-900 dark:border-accent-800 dark:bg-accent-950 dark:text-accent-100"
        >
          <Info size={16} aria-hidden className="mt-0.5 shrink-0" />
          <span>{t('sso.signedOut')}</span>
        </div>
      )}
      {googleError && <GoogleError code={googleError} />}
      {ssoError && (
        <div
          role="alert"
          className="mb-5 flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 px-3 py-2.5 text-sm text-red-900 dark:border-red-900 dark:bg-red-950 dark:text-red-100"
        >
          <CircleAlert size={16} aria-hidden className="mt-0.5 shrink-0" />
          <span>
            <strong className="block font-medium">
              {ssoError.startsWith('saml_logout') ? t('sso.errors.logoutTitle') : t('sso.errors.title')}
            </strong>
            {t(`sso.errors.${ssoError}`, { defaultValue: t('sso.errors.unknown') })}
          </span>
        </div>
      )}
      {googleEnabled && (
        <div className="mb-5">
          <GoogleButton intent="login" />
          <p className="mt-4 text-center text-xs uppercase tracking-wide muted">{t('google.or')}</p>
        </div>
      )}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (ssoActive) window.location.assign(ssoApi.startUrl(email.trim()));
          else login.mutate();
        }}
        className="card space-y-5"
      >
        <div>
          <HelpLabel htmlFor="email" help="account.loginEmail">
            {t('fields.email', { ns: 'common' })}
          </HelpLabel>
          <input
            id="email"
            type="email"
            autoComplete="email"
            className="input"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            required
          />
        </div>
        {ssoActive ? (
          <div className="flex items-start gap-2 rounded-lg border border-accent-200 bg-accent-50 px-3 py-2.5 text-sm text-accent-900 dark:border-accent-800 dark:bg-accent-950 dark:text-accent-100">
            <Building2 size={16} aria-hidden className="mt-0.5 shrink-0" />
            <span>
              {t('sso.explain')} <HelpTip id="account.sso" />
              {discover.data?.enforced && <span className="mt-1 block text-xs">{t('sso.enforcedNote')}</span>}
            </span>
          </div>
        ) : (
        <div>
          <label className="field" htmlFor="password">
            {t('fields.password', { ns: 'common' })}
          </label>
          <PasswordInput
            id="password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
          />
        </div>
        )}
        {loginError && <p role="alert" className="error">{errorMessage(loginError)}</p>}
        <button
          type="submit"
          className="btn-accent w-full"
          disabled={login.isPending || !email || (!ssoActive && !password)}
        >
          {ssoActive
            ? t('sso.continue')
            : login.isPending
              ? t('login.submitting')
              : t('login.submit')}
        </button>
        {viaSso && (
          <button
            type="button"
            className="block w-full text-center text-sm text-accent-700 underline hover:no-underline dark:text-accent-400"
            onClick={() => setUsePassword((v) => !v)}
          >
            {usePassword ? t('sso.useSso') : t('sso.usePassword')}
          </button>
        )}
      </form>
      <div className="mt-4">
        <PasskeyButton
          onSuccess={finish}
          onStart={() => {
            setMfaRestart(null);
            login.reset();
          }}
        />
      </div>
      {demoEnabled && !demoRequested && (
        <div className="mt-5">
          <p className="mb-3 text-center text-xs uppercase tracking-wide muted">{t('demo.or')}</p>
          <DemoStart allowSignup={allowSignup} />
        </div>
      )}
      <div className="mt-5 space-y-2 text-center text-sm muted">
        {config.data?.allow_public_signup && (
          <p>
            {t('login.noAccount')}{' '}
            <Link to="/signup" className="text-accent-700 underline hover:no-underline dark:text-accent-400">
              {t('login.createOne')}
            </Link>
          </p>
        )}
        {config.data?.email_enabled ? (
          <p>
            <Link to="/forgot-password" className="text-accent-700 underline hover:no-underline dark:text-accent-400">
              {t('login.forgotLink')}
            </Link>
          </p>
        ) : (
          <p>{t('login.forgotAskAdmin')}</p>
        )}
      </div>
    </AuthShell>
  );
}
