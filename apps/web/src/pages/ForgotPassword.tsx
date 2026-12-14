import { HelpLabel } from '@/components/ui/HelpLabel';
import { useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { MailCheck } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { authApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { AuthShell } from '@/pages/Login';

/** Public page: request a password-reset email. Never reveals if the address exists. */
export function ForgotPassword() {
  const { t } = useTranslation('auth');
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
          <h1 className="h-page">{t('forgot.disabledTitle')}</h1>
          <p className="mt-2 text-sm muted">{t('forgot.disabledBody')}</p>
        </header>
        <p className="text-center text-sm muted">
          <Link to="/login" className="text-accent-700 underline hover:no-underline dark:text-accent-400">
            {t('backToSignIn')}
          </Link>
        </p>
      </AuthShell>
    );
  }

  return (
    <AuthShell>
      <header className="mb-8">
        <h1 className="h-page">{t('forgot.title')}</h1>
        <p className="mt-2 text-sm muted">{t('forgot.intro')}</p>
      </header>
      {send.isSuccess ? (
        <div className="card space-y-3" role="status">
          <MailCheck size={20} aria-hidden className="text-accent-600" />
          <p className="text-sm">{t('forgot.sent')}</p>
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
            <HelpLabel htmlFor="email" help="account.resetLink">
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
          {send.error && <p role="alert" className="error">{errorMessage(send.error)}</p>}
          <button
            type="submit"
            className="btn-accent w-full"
            disabled={send.isPending || !email.trim()}
          >
            {send.isPending ? t('forgot.submitting') : t('forgot.submit')}
          </button>
        </form>
      )}
      <p className="mt-5 text-center text-sm muted">
        <Link to="/login" className="text-accent-700 underline hover:no-underline dark:text-accent-400">
          {t('backToSignIn')}
        </Link>
      </p>
    </AuthShell>
  );
}
