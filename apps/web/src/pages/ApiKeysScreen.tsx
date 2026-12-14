/**
 * Account > API keys tab (`/account?tab=api-keys`) — personal API-key management.
 * `<ApiKeysPanel />` is the tab body; the old
 * `/account/api-keys` URL redirects to the tab (see App.tsx).
 *
 * Keys belong to the current user. One can be limited to a single workspace at
 * creation time (enforced by the API); such a key cannot have `admin`.
 *
 * UX: list of existing keys with prefix + expiry + revoked-at. "New key"
 * button opens an inline form; on success a confirmation panel shows the
 * plaintext ONCE with a copy button + a clear warning that it won't be
 * shown again.
 */

import { Check, Copy } from 'lucide-react';
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Trans, useTranslation } from 'react-i18next';
import { KeyRound } from 'lucide-react';
import { EmptyState } from '@/components/ui/EmptyState';
import { apiKeysApi, workspacesApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import type { ApiKeyCreateResponse } from '@/api/types';
import { useAuthStore } from '@/state/auth';
import { Pagination } from '@/components/ui/Pagination';
import { clampPage, paginate } from '@/components/ui/paginate';
import { formatDate, formatInteger } from '@/i18n/format';
import { CodeBox } from '@/components/ui/CodeBox';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { HelpLabel } from '@/components/workspace/HelpLabel';
import { WithHelp } from '@/components/ui/HelpTip';
import { ErrorBanner } from '@/components/ui/ErrorBanner';

function isActive(k: {
  revoked_at: string | null;
  expires_at: string | null;
}): boolean {
  if (k.revoked_at) return false;
  if (k.expires_at && new Date(k.expires_at) < new Date()) return false;
  return true;
}

/** Scopes a key can be limited to. `admin` is only offered to superusers. */
const KEY_SCOPES = ['read', 'write', 'predict', 'track', 'llm', 'admin'] as const;
/** Least privilege: a new key starts read-only; the API also treats "no scopes" as read. */
const DEFAULT_SCOPES: readonly string[] = ['read'];

export function ApiKeysPanel() {
  const isSuperuser = useAuthStore((s) => !!s.user?.is_superuser);
  const { t } = useTranslation('settings');
  const qc = useQueryClient();
  const keys = useQuery({
    queryKey: ['api-keys'],
    queryFn: () => apiKeysApi.list(),
  });

  const workspaces = useQuery({
    queryKey: ['workspaces'],
    queryFn: () => workspacesApi.list(),
  });
  const workspaceName = (id: string) => workspaces.data?.find((w) => w.id === id)?.name ?? id;

  const [name, setName] = useState('');
  // '' = every workspace of the user.
  const [workspaceId, setWorkspaceId] = useState('');
  const [expiresInDays, setExpiresInDays] = useState<string>('');
  const [scopes, setScopes] = useState<string[]>([...DEFAULT_SCOPES]);
  // Holds the one-time plaintext after a successful create.
  const [justCreated, setJustCreated] = useState<ApiKeyCreateResponse | null>(null);
  const [copied, setCopied] = useState(false);
  const noScopes = scopes.length === 0;

  const create = useMutation({
    mutationFn: () =>
      apiKeysApi.create({
        name: name.trim(),
        expires_in_days: expiresInDays ? Number.parseInt(expiresInDays, 10) : null,
        scopes,
        ...(workspaceId ? { workspace_id: workspaceId } : {}),
      }),
    onSuccess: (resp) => {
      setJustCreated(resp);
      setName('');
      setExpiresInDays('');
      setWorkspaceId('');
      setScopes([...DEFAULT_SCOPES]);
      qc.invalidateQueries({ queryKey: ['api-keys'] });
    },
  });

  // The key waiting for the revoke confirmation.
  const [revokeTarget, setRevokeTarget] = useState<{ id: string; name: string } | null>(null);
  const revoke = useMutation({
    mutationFn: (id: string) => apiKeysApi.revoke(id),
    onSuccess: () => {
      setRevokeTarget(null);
      qc.invalidateQueries({ queryKey: ['api-keys'] });
    },
  });

  const [pageRaw, setPage] = useState(0);
  const page = clampPage(pageRaw, keys.data?.length ?? 0);

  return (
    <div className="space-y-5">
      <p className="hint">{t('apiKeys.subtitle')}</p>

      <div className="grid grid-cols-1 items-start gap-5 xl:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
        <div className="space-y-4">
          {/* ────────── one-time plaintext panel */}
          {justCreated && (
            <div className="card border-accent-500/50 space-y-3">
              <h2 className="flex items-center gap-1.5 text-sm font-medium text-accent-700 dark:text-accent-400">
                <Check size={14} aria-hidden />
                {t('apiKeys.createdTitle')}
              </h2>
              <p className="hint">
                <Trans t={t} i18nKey="apiKeys.createdBody" components={{ strong: <strong /> }} />
              </p>
              <CodeBox raw>{justCreated.token}</CodeBox>
              <p className="hint">
                {t('apiKeys.usageHint')} <code className="font-mono text-xs">X-API-Key: {'<key>'}</code>
              </p>
              <div className="flex items-center justify-end gap-2">
                <button
                  className="btn-secondary"
                  onClick={() => {
                    void navigator.clipboard?.writeText(justCreated.token);
                    setCopied(true);
                    window.setTimeout(() => setCopied(false), 2000);
                  }}
                >
                  {copied ? <Check size={14} aria-hidden /> : <Copy size={14} aria-hidden />}
                  {copied ? t('actions.copied', { ns: 'common' }) : t('actions.copy', { ns: 'common' })}
                </button>
                <button className="btn-primary" onClick={() => setJustCreated(null)}>
                  {t('apiKeys.savedIt')}
                </button>
              </div>
            </div>
          )}

          {/* ────────── create form */}
          <div className="card space-y-4">
            <h2 className="text-sm font-medium text-ink-900 dark:text-ink-50">{t('apiKeys.newTitle')}</h2>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                if (name.trim() && !noScopes && !create.isPending) create.mutate();
              }}
              className="space-y-4"
            >
              <div>
                <HelpLabel htmlFor="key-name" help="workspace.apiKey">
                  {t('apiKeys.nameLabel')} <span className="text-danger-700 dark:text-danger-400">*</span>
                </HelpLabel>
                <input
                  id="key-name"
                  className="input"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder={t('apiKeys.namePlaceholder')}
                  required
                />
              </div>
              <div>
                <HelpLabel htmlFor="key-expiry" help="workspace.apiKeyExpiry">
                  {t('apiKeys.expiryLabel')}
                </HelpLabel>
                <input
                  id="key-expiry"
                  type="number"
                  min={1}
                  max={3650}
                  className="input"
                  value={expiresInDays}
                  onChange={(e) => setExpiresInDays(e.target.value)}
                  placeholder={t('apiKeys.expiryPlaceholder')}
                />
              </div>
              <div>
                <HelpLabel htmlFor="key-workspace" help="workspace.apiKeyWorkspace">
                  {t('apiKeys.workspaceLabel')}
                </HelpLabel>
                <select
                  id="key-workspace"
                  className="input"
                  value={workspaceId}
                  onChange={(e) => {
                    setWorkspaceId(e.target.value);
                    if (e.target.value) setScopes((prev) => prev.filter((x) => x !== 'admin'));
                  }}
                >
                  <option value="">{t('apiKeys.workspaceAll')}</option>
                  {(workspaces.data ?? []).map((w) => (
                    <option key={w.id} value={w.id}>
                      {w.name}
                    </option>
                  ))}
                </select>
                <p className="hint mt-1">{t('apiKeys.workspaceHint')}</p>
              </div>
              <fieldset>
                <legend className="field">
                  <WithHelp id="workspace.apiKeyScopes">{t('apiKeys.scopesLabel')}</WithHelp>
                </legend>
                <div className="flex flex-wrap gap-4">
                  {KEY_SCOPES.filter((sc) => sc !== 'admin' || (isSuperuser && !workspaceId)).map((sc) => (
                    <label key={sc} className="flex items-center gap-2 text-sm text-ink-700 dark:text-ink-300">
                      <input
                        type="checkbox"
                        checked={scopes.includes(sc)}
                        onChange={(e) =>
                          setScopes((prev) => (e.target.checked ? [...prev, sc] : prev.filter((x) => x !== sc)))
                        }
                      />
                      {t(`apiKeys.scope.${sc}`)}
                    </label>
                  ))}
                </div>
                <p className="hint mt-1">{t('apiKeys.scopesHint')}</p>
                {noScopes && (
                  <p className="error mt-1" role="alert">
                    {t('apiKeys.scopesRequired')}
                  </p>
                )}
              </fieldset>
              {create.error && <ErrorBanner error={create.error} />}
              <button
                type="submit"
                className="btn-primary"
                disabled={create.isPending || !name.trim() || noScopes}
              >
                {create.isPending ? t('apiKeys.submitting') : t('apiKeys.submit')}
              </button>
            </form>
          </div>
        </div>

        {/* ────────── existing keys */}
        <section>
          <header className="mb-3 flex items-baseline justify-between">
            <h2 className="text-sm font-medium text-ink-900 dark:text-ink-50">{t('apiKeys.yourKeys')}</h2>
            <span className="hint">{t('apiKeys.total', { total: formatInteger(keys.data?.length ?? 0) })}</span>
          </header>

          {keys.isLoading && <p className="hint">{t('states.loading', { ns: 'common' })}</p>}
          {keys.error && <ErrorBanner error={keys.error} />}

          {keys.data && keys.data.length === 0 && (
            <EmptyState icon={KeyRound} title={t('apiKeys.emptyTitle')} description={t('apiKeys.empty')} />
          )}

          {keys.data && keys.data.length > 0 && (
            <div className="card p-0 overflow-hidden">
              <div className="overflow-x-auto table-scroll">
                <table className="w-full text-sm">
                  <thead className="bg-white text-ink-500 dark:bg-ink-900">
                    <tr>
                      <th className="px-4 py-2 text-left font-medium">{t('fields.name', { ns: 'common' })}</th>
                      <th className="px-4 py-2 text-left font-medium"><WithHelp id="workspace.apiKeyPrefix">{t('apiKeys.prefixColumn')}</WithHelp></th>
                      <th className="px-4 py-2 text-left font-medium">{t('fields.status', { ns: 'common' })}</th>
                      <th className="px-4 py-2 text-left font-medium"><WithHelp id="workspace.apiKeyScopes">{t('apiKeys.scopesColumn')}</WithHelp></th>
                      <th className="px-4 py-2 text-left font-medium"><WithHelp id="workspace.apiKeyLastUsed">{t('apiKeys.lastUsedColumn')}</WithHelp></th>
                      <th className="px-4 py-2 text-left font-medium">{t('apiKeys.expiresColumn')}</th>
                      <th className="px-4 py-2 text-left font-medium">{t('fields.created', { ns: 'common' })}</th>
                      <th className="px-4 py-2 text-right font-medium">{t('apiKeys.actionColumn')}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {paginate(keys.data, page).map((k) => (
                      <tr
                        key={k.id}
                        className="border-t border-ink-200 hover:bg-ink-50 dark:border-ink-800 dark:hover:bg-ink-800/40"
                      >
                        <td className="px-4 py-2 font-medium text-ink-900 dark:text-ink-50">
                          {k.name}
                          {k.workspace_id && (
                            <span className="block text-xs font-normal text-ink-500">
                              {t('apiKeys.onlyWorkspace', { name: workspaceName(k.workspace_id) })}
                            </span>
                          )}
                        </td>
                        <td className="px-4 py-2 font-mono text-xs text-ink-500">
                          {k.prefix}…
                        </td>
                        <td
                          className={`px-4 py-2 ${
                            isActive(k)
                              ? 'text-success-700 dark:text-success-400'
                              : 'text-ink-500'
                          }`}
                        >
                          {k.revoked_at
                            ? t('apiKeys.statusRevoked')
                            : isActive(k)
                              ? t('apiKeys.statusActive')
                              : t('apiKeys.statusExpired')}
                        </td>
                        <td className="px-4 py-2 text-xs text-ink-500">
                          {(k.scopes?.length ? k.scopes : DEFAULT_SCOPES)
                            .map((sc) => t(`apiKeys.scopeShort.${sc}`, { defaultValue: sc }))
                            .join(', ')}
                        </td>
                        <td className="px-4 py-2 text-xs text-ink-500">
                          {k.last_used_at ? formatDate(k.last_used_at, 'date') : t('apiKeys.neverUsed')}
                        </td>
                        <td className="px-4 py-2 text-xs text-ink-500">
                          {k.expires_at ? formatDate(k.expires_at, 'date') : t('apiKeys.neverExpires')}
                        </td>
                        <td className="px-4 py-2 text-xs text-ink-500">
                          {formatDate(k.created_at, 'date')}
                        </td>
                        <td className="px-4 py-2 text-right">
                          {!k.revoked_at && (
                            <button
                              className="btn-ghost text-xs"
                              onClick={() => {
                                revoke.reset();
                                setRevokeTarget({ id: k.id, name: k.name });
                              }}
                            >
                              {t('apiKeys.revoke')}
                            </button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
          <Pagination page={page} total={keys.data?.length ?? 0} onPage={setPage} className="mt-3" />
          <ConfirmDialog
            open={!!revokeTarget}
            title={t('apiKeys.revokeTitle')}
            body={t('apiKeys.revokeConfirm', { name: revokeTarget?.name ?? '' })}
            confirmLabel={revoke.isPending ? t('apiKeys.revoking') : t('apiKeys.revoke')}
            pending={revoke.isPending}
            error={revoke.error ? errorMessage(revoke.error) : undefined}
            onConfirm={() => revokeTarget && revoke.mutate(revokeTarget.id)}
            onClose={() => setRevokeTarget(null)}
          />
        </section>
      </div>
    </div>
  );
}
