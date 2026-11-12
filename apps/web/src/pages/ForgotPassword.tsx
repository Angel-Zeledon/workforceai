import { useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { MailCheck } from 'lucide-react';
import { authApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { AuthShell } from '@/pages/Login';

/** Public page: request a password-reset email. Never reveals if the address exists. */
export function ForgotPassword() {
  const config = useQuery({
    queryKey: ['auth', 'config'],
    queryFn: authApi.config,
    retry: false,
  });
  const [email, setEmail] = useState('');
  const send = useMutation({ mutationFn: () => authApi.forgotPassword(email.trim()) });

  if (config.data && !config.data.email_enabled) {
    return (
      <AuthShell>
        <header className="mb-8">
          <h1 className="h-page">Reset your password</h1>
          <p className="mt-2 text-sm muted">
            Email is not set up on this server. Ask your workspace administrator to reset your
            password.
          </p>
        </header>
        <p className="text-center text-sm muted">
          <Link to="/login" className="text-accent-600 hover:underline">
            Back to sign in
          </Link>
        </p>
      </AuthShell>
    );
  }

  return (
    <AuthShell>
      <header className="mb-8">
        <h1 className="h-page">Forgot password?</h1>
        <p className="mt-2 text-sm muted">
          Enter your email and we will send you a link to choose a new one.
        </p>
      </header>
      {send.isSuccess ? (
        <div className="card space-y-3" role="status">
          <MailCheck size={20} aria-hidden className="text-accent-600" />
          <p className="text-sm">
            If an account exists for that email, a reset link is on its way. The link works once
            and expires in 30 minutes.
          </p>
        </div>
      ) : (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            send.mutate();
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
          {send.error && <p className="error">{errorMessage(send.error)}</p>}
          <button
            type="submit"
            className="btn-accent w-full"
            disabled={send.isPending || !email.trim()}
          >
            {send.isPending ? 'Sending...' : 'Send reset link'}
          </button>
        </form>
      )}
      <p className="mt-5 text-center text-sm muted">
        <Link to="/login" className="text-accent-600 hover:underline">
          Back to sign in
        </Link>
      </p>
    </AuthShell>
  );
}
