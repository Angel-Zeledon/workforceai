import { HelpLabel } from '@/components/ui/HelpLabel';
import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { setupApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { useAuthStore } from '@/state/auth';
import { BrandMark } from '@/components/BrandMark';
import { SETUP_STATUS_KEY } from '@/components/BootstrapGate';
import { PasswordInput } from '@/components/PasswordInput';
import { MIN_PASSWORD, MAX_PASSWORD_BYTES, passwordBytes } from '@/components/passwordRules';
import type { SetupStatus } from '@/api/types';

/**
 * First-run wizard. Creates the admin user + the default workspace in one
 * shot. After success, the token pair lands in the auth store and the UI
 * jumps to /.
 *
 * Routing around it lives in `BootstrapGate`: every route comes here until
 * the server is bootstrapped, and /setup goes to /login afterwards (the API
 * rejects a second bootstrap with 409 anyway).
 */
export function Setup() {
  const nav = useNavigate();
  const setTokens = useAuthStore((s) => s.setTokens);
  const { t } = useTranslation('auth');

  const qc = useQueryClient();

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [show, setShow] = useState(false);
  const [displayName, setDisplayName] = useState('');
  // The default name is seeded in the language the admin sees at setup.
  const [workspace, setWorkspace] = useState(() => t('setup.defaultWorkspace'));

  const boot = useMutation({
    mutationFn: () =>
      setupApi.bootstrap({
        email,
        password,
        display_name: displayName || null,
        workspace_name: workspace,
      }),
    onSuccess: (pair) => {
      setTokens(pair);
      // Tell the bootstrap gate, or it would send '/' straight back here.
      qc.setQueryData<SetupStatus>(SETUP_STATUS_KEY, (prev) => ({
        user_count: Math.max(1, prev?.user_count ?? 0),
        workspace_count: Math.max(1, prev?.workspace_count ?? 0),
        is_bootstrapped: true,
      }));
      nav('/', { replace: true });
    },
  });

  const tooShort = password.length > 0 && password.length < MIN_PASSWORD;
  const tooLong = passwordBytes(password) > MAX_PASSWORD_BYTES;
  const mismatch = confirm.length > 0 && password !== confirm;
  const canSubmit =
    email.trim().length > 0 &&
    password.length >= MIN_PASSWORD &&
    !tooLong &&
    password === confirm &&
    workspace.trim().length > 0 &&
    !boot.isPending;

  return (
    <div className="min-h-screen flex items-center justify-center px-4">
      <div className="w-full max-w-form">
        <header className="mb-8">
          <BrandMark size={40} className="mb-4" aria-hidden />
          <h1 className="h-page">{t('setup.title')}</h1>
          <p className="mt-2 text-sm muted">{t('setup.intro')}</p>
        </header>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (canSubmit) boot.mutate();
          }}
          className="card space-y-5"
        >
          <div>
            <HelpLabel htmlFor="email" help="account.adminAccount">
              {t('setup.adminEmail')}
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
            <HelpLabel htmlFor="password" help="account.passwordRules">
              {t('fields.password', { ns: 'common' })}
            </HelpLabel>
            <PasswordInput
              id="password"
              autoComplete="new-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              shown={show}
              onShownChange={setShow}
              aria-describedby="password-rule"
              aria-invalid={tooShort || tooLong || undefined}
              required
            />
            <p
              id="password-rule"
              className={`hint mt-1 ${tooShort || tooLong ? 'text-danger-700 dark:text-danger-400' : ''}`}
            >
              {tooLong
                ? t('signup.passwordTooLong', { max: MAX_PASSWORD_BYTES })
                : t('setup.passwordHint', { min: MIN_PASSWORD, max: MAX_PASSWORD_BYTES })}
            </p>
          </div>

          <div>
            <label className="field" htmlFor="confirm">
              {t('signup.confirmPassword')}
            </label>
            <PasswordInput
              id="confirm"
              autoComplete="new-password"
              value={confirm}
              onChange={(e) => setConfirm(e.target.value)}
              shown={show}
              onShownChange={setShow}
              aria-describedby={mismatch ? 'confirm-error' : undefined}
              aria-invalid={mismatch || undefined}
              required
            />
            {mismatch && (
              <p id="confirm-error" role="alert" className="mt-1 text-xs text-danger-700 dark:text-danger-400">
                {t('passwordMismatch')}
              </p>
            )}
          </div>

          <div>
            <label className="field" htmlFor="display">
              {t('setup.displayName')}
            </label>
            <input
              id="display"
              type="text"
              className="input"
              value={displayName}
              onChange={(e) => setDisplayName(e.target.value)}
            />
          </div>

          <div>
            <HelpLabel htmlFor="workspace" help="workspace.workspace">
              {t('setup.workspaceName')}
            </HelpLabel>
            <input
              id="workspace"
              type="text"
              className="input"
              value={workspace}
              onChange={(e) => setWorkspace(e.target.value)}
              required
            />
          </div>

          {boot.error && <p className="error">{errorMessage(boot.error)}</p>}

          <button type="submit" className="btn-primary w-full" disabled={!canSubmit}>
            {boot.isPending ? t('setup.submitting') : t('setup.submit')}
          </button>
        </form>
      </div>
    </div>
  );
}
