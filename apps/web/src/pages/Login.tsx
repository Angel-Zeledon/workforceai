import { useEffect, useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { authApi, setupApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { useAuthStore } from '@/state/auth';
import { NetworkAnimation } from '@/components/NetworkAnimation';
import { LegalFooter } from '@/legal/LegalFooter';

/** Split-layout shell shared by Login and Signup. */
export function AuthShell({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex min-h-screen bg-[#f7f7f8] dark:bg-ink-950">
      <aside
        className="relative hidden w-[45%] max-w-[640px] overflow-hidden text-white min-[900px]:block"
        style={{ background: 'linear-gradient(135deg, #2563eb, #06b6d4)' }}
      >
        <NetworkAnimation />
        <div className="relative z-10 flex h-full flex-col justify-end p-12">
          <h2 className="text-4xl font-semibold tracking-tight">PyCaret</h2>
          <p className="mt-2 text-lg text-white/90">
            Build, compare and ship ML models visually.
          </p>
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
        <h1 className="h-page">Sign in</h1>
        <p className="mt-2 text-sm muted">
          Welcome back.{' '}
          {status.data?.is_bootstrapped === false && (
            <Link to="/setup" className="text-accent-600 hover:underline">
              First time? Run setup.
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
            Email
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
            Password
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
        {login.error && <p className="error">{errorMessage(login.error)}</p>}
        <button
          type="submit"
          className="btn-accent w-full"
          disabled={login.isPending || !email || !password}
        >
          {login.isPending ? 'Signing in…' : 'Sign in'}
        </button>
      </form>
      <div className="mt-5 space-y-2 text-center text-sm muted">
        {config.data?.allow_public_signup && (
          <p>
            No account?{' '}
            <Link to="/signup" className="text-accent-600 hover:underline">
              Create one
            </Link>
          </p>
        )}
        {config.data?.email_enabled ? (
          <p>
            <Link to="/forgot-password" className="text-accent-600 hover:underline">
              Forgot password?
            </Link>
          </p>
        ) : (
          <p>
            Forgot your password? Ask your workspace administrator to reset it.
          </p>
        )}
      </div>
    </AuthShell>
  );
}
