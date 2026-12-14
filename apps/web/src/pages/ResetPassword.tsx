import { HelpLabel } from '@/components/ui/HelpLabel';
import { useEffect, useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Link, useSearchParams } from 'react-router-dom';
import { CircleCheck } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { authApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { AuthShell } from '@/pages/Login';
import { PasswordInput } from '@/components/PasswordInput';

const MIN_PASSWORD = 10;
const MAX_PASSWORD_BYTES = 72;

/** Public page: choose a new password from an emailed reset link. */
export function ResetPassword() {
  const { t } = useTranslation('auth');
  const [params] = useSearchParams();
  // Keep the token in state and scrub it from the address bar / history.
  const [token] = useState(() => params.get('token') ?? '');
  useEffect(() => {
    if (token) window.history.replaceState(window.history.state, '', window.location.pathname);
  }, [token]);
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [show, setShow] = useState(false);

  const bytes = new TextEncoder().encode(password).length;
  const problem =
    password.length > 0 && password.length < MIN_PASSWORD
      ? t('reset.tooShort', { min: MIN_PASSWORD })
      : bytes > MAX_PASSWORD_BYTES
        ? t('reset.tooLong', { max: MAX_PASSWORD_BYTES })
        : confirm.length > 0 && confirm !== password
          ? t('passwordMismatch')
          : null;

  const reset = useMutation({
    mutationFn: () => authApi.resetPassword({ token, new_password: password }),
  });

  if (!token) {
    return (
      <AuthShell>
        <header className="mb-8">
          <h1 className="h-page">{t('reset.missingTitle')}</h1>
          <p className="mt-2 text-sm muted">
            {t('reset.missingBody')}{' '}
            <Link to="/forgot-password" className="text-accent-700 underline hover:no-underline dark:text-accent-400">
              {t('reset.requestNew')}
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
          <h1 className="h-page">{t('reset.doneTitle')}</h1>
          <p className="text-sm">{t('reset.doneBody')}</p>
          <Link to="/login" className="btn-accent w-full">
            {t('reset.goToSignIn')}
          </Link>
        </div>
      </AuthShell>
    );
  }

  return (
    <AuthShell>
      <header className="mb-8">
        <h1 className="h-page">{t('reset.title')}</h1>
        <p className="mt-2 text-sm muted">{t('reset.minHint', { min: MIN_PASSWORD })}</p>
      </header>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          reset.mutate();
        }}
        className="card space-y-5"
      >
        <div>
          <HelpLabel htmlFor="new-password" help="account.passwordRules">
            {t('reset.newPassword')}
          </HelpLabel>
          <PasswordInput
            id="new-password"
            autoComplete="new-password"
            shown={show}
            onShownChange={setShow}
            aria-describedby={problem ? 'reset-problem' : undefined}
            aria-invalid={problem ? true : undefined}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
          />
        </div>
        <div>
          <HelpLabel htmlFor="confirm-password" help="account.acctConfirmPassword">
            {t('reset.confirmPassword')}
          </HelpLabel>
          <PasswordInput
            id="confirm-password"
            autoComplete="new-password"
            shown={show}
            onShownChange={setShow}
            aria-describedby={problem ? 'reset-problem' : undefined}
            aria-invalid={problem ? true : undefined}
            value={confirm}
            onChange={(e) => setConfirm(e.target.value)}
            required
          />
        </div>
        {problem && <p id="reset-problem" role="alert" className="error">{problem}</p>}
        {reset.error && (
          <p role="alert" className="error">
            {errorMessage(reset.error)}{' '}
            <Link to="/forgot-password" className="underline">
              {t('reset.requestNew')}
            </Link>
          </p>
        )}
        <button
          type="submit"
          className="btn-accent w-full"
          disabled={reset.isPending || !password || !confirm || problem !== null}
        >
          {reset.isPending ? t('reset.submitting') : t('reset.submit')}
        </button>
      </form>
    </AuthShell>
  );
}
