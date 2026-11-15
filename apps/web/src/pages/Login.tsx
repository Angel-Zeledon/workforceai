import { useEffect, useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { authApi, setupApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { useAuthStore } from '@/state/auth';
import { NetworkAnimation } from '@/components/NetworkAnimation';
import { LegalFooter } from '@/legal/LegalFooter';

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
          <h2 className="text-4xl font-semibold tracking-tight">PyCaret</h2>
          <p className="mt-2 text-lg text-white/90">{t('shell.tagline')}</p>
        </div>
      </aside>
      <main className="flex flex-1 flex-col items-center justify-center px-4 py-10">
        <div className="w-full max-w-form">{children}</div>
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

  // If the server hasn't been bootstrapped yet, push the user into setup.
  const status = useQuery({
    queryKey: ['setup', 'status'],
    queryFn: setupApi.status,
  });
  useEffect(() => {
    if (status.data && !status.data.is_bootstrapped)
      nav('/setup', { replace: true });
  }, [status.data, nav]);

  const config = useQuery({
    queryKey: ['auth', 'config'],
    queryFn: authApi.config,
    retry: false,
  });

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');

  const login = useMutation({
    mutationFn: () => authApi.login({ email, password }),
    onSuccess: (pair) => {
      setTokens(pair);
      const from = (loc.state as { from?: string } | null)?.from ?? '/';
      nav(from, { replace: true });
    },
  });

  return (
    <AuthShell>
      <header className="mb-8">
        <h1 className="h-page">{t('login.title')}</h1>
        <p className="mt-2 text-sm muted">
          {t('login.welcome')}{' '}
          {status.data?.is_bootstrapped === false && (
            <Link to="/setup" className="text-accent-700 underline hover:no-underline dark:text-accent-400">
              {t('login.runSetup')}
            </Link>
          )}
        </p>
      </header>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          login.mutate();
        }}
        className="card space-y-5"
      >
        <div>
          <label className="field" htmlFor="email">
            {t('fields.email', { ns: 'common' })}
          </label>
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
          <input
            id="password"
            type="password"
            autoComplete="current-password"
            className="input"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
          />
        </div>
        {login.error && <p role="alert" className="error">{errorMessage(login.error)}</p>}
        <button
          type="submit"
          className="btn-accent w-full"
          disabled={login.isPending || !email || !password}
        >
          {login.isPending ? t('login.submitting') : t('login.submit')}
        </button>
      </form>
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
