import { useEffect, useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Link, useSearchParams } from 'react-router-dom';
import { CircleCheck } from 'lucide-react';
import { authApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { AuthShell } from '@/pages/Login';

const MIN_PASSWORD = 10;
const MAX_PASSWORD_BYTES = 72;

/** Public page: choose a new password from an emailed reset link. */
export function ResetPassword() {
  const [params] = useSearchParams();
  // Keep the token in state and scrub it from the address bar / history.
  const [token] = useState(() => params.get('token') ?? '');
  useEffect(() => {
    if (token) window.history.replaceState(window.history.state, '', window.location.pathname);
  }, [token]);
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');

  const bytes = new TextEncoder().encode(password).length;
  const problem =
    password.length > 0 && password.length < MIN_PASSWORD
      ? `Use at least ${MIN_PASSWORD} characters.`
      : bytes > MAX_PASSWORD_BYTES
        ? `Use at most ${MAX_PASSWORD_BYTES} bytes (long or non-Latin passwords count more).`
        : confirm.length > 0 && confirm !== password
          ? 'Passwords do not match.'
          : null;

  const reset = useMutation({
    mutationFn: () => authApi.resetPassword({ token, new_password: password }),
  });

  if (!token) {
    return (
      <AuthShell>
        <header className="mb-8">
          <h1 className="h-page">Reset link missing</h1>
          <p className="mt-2 text-sm muted">
            This page needs the link from your reset email.{' '}
            <Link to="/forgot-password" className="text-accent-600 hover:underline">
              Request a new link
            </Link>
          </p>
        </header>
      </AuthShell>
    );
  }

  if (reset.isSuccess) {
    return (
      <AuthShell>
        <div className="card space-y-3" role="status">
          <CircleCheck size={20} aria-hidden className="text-accent-600" />
          <h1 className="h-page">Password updated</h1>
          <p className="text-sm">
            Your password was changed. Sign in with the new one; your other sessions are signed
            out.
          </p>
          <Link to="/login" className="btn-accent w-full">
            Go to sign in
          </Link>
        </div>
      </AuthShell>
    );
  }

  return (
    <AuthShell>
      <header className="mb-8">
        <h1 className="h-page">Choose a new password</h1>
        <p className="mt-2 text-sm muted">At least {MIN_PASSWORD} characters.</p>
      </header>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          reset.mutate();
        }}
        className="card space-y-5"
      >
        <div>
          <label className="field" htmlFor="new-password">
            New password
          </label>
          <input
            id="new-password"
            type="password"
            autoComplete="new-password"
            className="input"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
          />
        </div>
        <div>
          <label className="field" htmlFor="confirm-password">
            Confirm new password
          </label>
          <input
            id="confirm-password"
            type="password"
            autoComplete="new-password"
            className="input"
            value={confirm}
            onChange={(e) => setConfirm(e.target.value)}
            required
          />
        </div>
        {problem && <p className="error">{problem}</p>}
        {reset.error && (
          <p className="error">
            {errorMessage(reset.error)}{' '}
            <Link to="/forgot-password" className="underline">
              Request a new link
            </Link>
          </p>
        )}
        <button
          type="submit"
          className="btn-accent w-full"
          disabled={reset.isPending || !password || !confirm || problem !== null}
        >
          {reset.isPending ? 'Saving...' : 'Set new password'}
        </button>
      </form>
    </AuthShell>
  );
}
