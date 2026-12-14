import { HelpLabel } from '@/components/ui/HelpLabel';
import { legalUrl } from '@/legal/legalUrl';
import { HelpTip } from '@/components/ui/HelpTip';
import { useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { Eye, EyeOff } from 'lucide-react';
import { Trans, useTranslation } from 'react-i18next';
import { authApi } from '@/api/endpoints';
import { useAuthStore } from '@/state/auth';
import { AuthShell } from '@/pages/Login';
import { returnPath } from '@/state/sessionRouting';
import { FullPageLoader } from '@/components/FullPageState';
import { Checkbox } from '@/components/ui/Checkbox';
import { CheckInbox } from '@/pages/VerifyEmail';
import { DemoStart } from '@/components/Demo';
import { GoogleButton, GoogleError } from '@/components/GoogleButton';
import { ErrorBanner } from '@/components/ui/ErrorBanner';

const MIN_PASSWORD = 10;
const MAX_PASSWORD_BYTES = 72;

export function Signup() {
  const nav = useNavigate();
  const loc = useLocation();
  const setTokens = useAuthStore((s) => s.setTokens);
  const { t } = useTranslation('auth');
  const config = useQuery({
    queryKey: ['auth', 'config'],
    queryFn: authApi.config,
    retry: false,
  });

  const googleError = new URLSearchParams(loc.search).get('google_error');
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [show, setShow] = useState(false);
  const [agree, setAgree] = useState(false);
  // Verification on and the follow-up sign-in failed: show "check your inbox".
  const [pending, setPending] = useState(false);

  const tooLong =
    new TextEncoder().encode(password).length > MAX_PASSWORD_BYTES;
  const mismatch = confirm.length > 0 && password !== confirm;
  const tooShort = password.length > 0 && password.length < MIN_PASSWORD;
  const valid =
    email.length > 0 &&
    password.length >= MIN_PASSWORD &&
    !tooLong &&
    password === confirm &&
    agree;

  const signup = useMutation({
    mutationFn: async () => {
      const res = await authApi.signup({
        email,
        password,
        display_name: name.trim() || undefined,
        accept_terms: true,
      });
      if ('access_token' in res) return res;
      // Verification on: the server answers the same for new and taken
      // addresses and returns no tokens. Sign in with the password just
      // chosen; a new account lands on the verify screen. If that fails
      // (the address was already registered), show the generic notice.
      try {
        return await authApi.login({ email, password });
      } catch {
        return null;
      }
    },
    onSuccess: (pair) => {
      if (!pair) {
        setPending(true);
        return;
      }
      setTokens(pair);
      nav(returnPath(loc.state) ?? '/', { replace: true });
    },
  });

  if (pending) return <CheckInbox />;

  // Don't flash the form at someone the server won't let sign up.
  if (config.isPending) return <FullPageLoader />;

  if (config.data && !config.data.allow_public_signup) {
    return (
      <AuthShell>
        <h1 className="h-page">{t('signup.closedTitle')}</h1>
        <p className="mt-2 text-sm muted">{t('signup.closedBody')}</p>
        <Link
          to="/login"
          className="mt-4 inline-block text-sm text-accent-700 hover:underline dark:text-accent-400"
        >
          {t('backToSignIn')}
        </Link>
        {config.data.demo_enabled && (
          <div className="mt-8">
            <DemoStart allowSignup={false} />
          </div>
        )}
      </AuthShell>
    );
  }

  return (
    <AuthShell>
      <header className="mb-8">
        <h1 className="h-page">{t('signup.title')}</h1>
        <p className="mt-2 text-sm muted">
          {t('signup.haveAccount')}{' '}
          <Link to="/login" className="text-accent-700 underline hover:no-underline dark:text-accent-400">
            {t('signup.signIn')}
          </Link>
        </p>
      </header>
      {googleError && <GoogleError code={googleError} />}
      {config.data?.google_enabled && (
        <div className="mb-5">
          <GoogleButton intent="signup" />
          <p className="mt-4 text-center text-xs uppercase tracking-wide muted">{t('google.or')}</p>
        </div>
      )}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (valid) signup.mutate();
        }}
        className="card space-y-5"
      >
        <div>
          <HelpLabel htmlFor="name" help="account.signupName">
            {t('signup.name')}
          </HelpLabel>
          <input
            id="name"
            className="input"
            autoComplete="name"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        </div>
        <div>
          <HelpLabel htmlFor="email" help="account.signupEmail">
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
        <div>
          <label className="field" htmlFor="password">
            {t('fields.password', { ns: 'common' })}
          </label>
          <div className="relative">
            <input
              id="password"
              type={show ? 'text' : 'password'}
              autoComplete="new-password"
              className="input pr-10"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              aria-describedby="password-rule"
              aria-invalid={tooShort || tooLong || undefined}
              required
            />
            <button
              type="button"
              aria-label={show ? t('signup.hidePassword') : t('signup.showPassword')}
              onClick={() => setShow((v) => !v)}
              className="absolute inset-y-0 right-0 flex w-10 items-center justify-center text-ink-500 hover:text-ink-900 dark:hover:text-ink-50"
            >
              {show ? <EyeOff size={16} /> : <Eye size={16} />}
            </button>
          </div>
          <p
            id="password-rule"
            className={`mt-1 text-xs ${tooShort || tooLong ? 'text-danger-700 dark:text-danger-400' : 'text-ink-500'}`}
          >
            {tooLong
              ? t('signup.passwordTooLong', { max: MAX_PASSWORD_BYTES })
              : t('signup.passwordRule', { min: MIN_PASSWORD, max: MAX_PASSWORD_BYTES })}{' '}
            <HelpTip id="account.passwordRules" className="align-middle" />
          </p>
        </div>
        <div>
          <HelpLabel htmlFor="confirm" help="account.acctConfirmPassword">
            {t('signup.confirmPassword')}
          </HelpLabel>
          <input
            id="confirm"
            type={show ? 'text' : 'password'}
            autoComplete="new-password"
            className="input"
            value={confirm}
            onChange={(e) => setConfirm(e.target.value)}
            aria-describedby={mismatch ? 'confirm-error' : undefined}
            aria-invalid={mismatch || undefined}
            required
          />
          {mismatch && (
            <p id="confirm-error" role="alert" className="mt-1 text-xs text-danger-700 dark:text-danger-400">{t('passwordMismatch')}</p>
          )}
        </div>
        <div className="flex items-start gap-1">
        <label className="flex items-start gap-2 text-sm text-ink-700 dark:text-ink-300">
          <Checkbox checked={agree} onChange={setAgree} className="mt-0.5" />
          <span>
            <Trans
              t={t}
              i18nKey="signup.agree"
              components={{
                terms: <a href={legalUrl('terms')} target="_blank" rel="noopener noreferrer" className="text-accent-700 underline hover:no-underline dark:text-accent-400" />,
                privacy: <a href={legalUrl('privacy')} target="_blank" rel="noopener noreferrer" className="text-accent-700 underline hover:no-underline dark:text-accent-400" />,
              }}
            />
          </span>
        </label>
        <HelpTip id="account.signupAgree" className="mt-0.5" />
        </div>
        {signup.error && <ErrorBanner error={signup.error} />}
        <button
          type="submit"
          className="btn-accent w-full"
          disabled={!valid || signup.isPending}
        >
          {signup.isPending ? t('signup.submitting') : t('signup.submit')}
        </button>
      </form>
      {config.data?.demo_enabled && (
        <div className="mt-5">
          <p className="mb-3 text-center text-xs uppercase tracking-wide muted">{t('demo.or')}</p>
          <DemoStart allowSignup />
        </div>
      )}
    </AuthShell>
  );
}
