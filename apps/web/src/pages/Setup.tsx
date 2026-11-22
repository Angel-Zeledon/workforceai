import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { setupApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { useAuthStore } from '@/state/auth';
import { BrandMark } from '@/components/BrandMark';
import { SETUP_STATUS_KEY } from '@/components/BootstrapGate';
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

  const canSubmit =
    email.trim().length > 0 &&
    password.length >= 8 &&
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
            <label className="field" htmlFor="email">
              {t('setup.adminEmail')}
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
              autoComplete="new-password"
              className="input"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              minLength={8}
              required
            />
            <p className="hint mt-1">{t('setup.passwordHint')}</p>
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
            <label className="field" htmlFor="workspace">
              {t('setup.workspaceName')}
            </label>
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
