/**
 * /account/api-keys — personal API-key management.
 *
 * Not workspace-scoped: keys are issued against the current user. A workspace
 * scope can be attached at creation time for fine-grained access control;
 * middleware that enforces it is session-20 work.
 *
 * UX: list of existing keys with prefix + expiry + revoked-at. "New key"
 * button opens an inline form; on success a confirmation panel shows the
 * plaintext ONCE with a copy button + a clear warning that it won't be
 * shown again.
 */

import { Check } from 'lucide-react';
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { Trans, useTranslation } from 'react-i18next';
import { apiKeysApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import type { ApiKeyCreateResponse } from '@/api/types';
import { PageHeader } from '@/components/ui/PageHeader';
import { Pagination } from '@/components/ui/Pagination';
import { clampPage, paginate } from '@/components/ui/paginate';
import { formatDate, formatInteger } from '@/i18n/format';
import { CodeBox } from '@/components/ui/CodeBox';

function isActive(k: {
  revoked_at: string | null;
  expires_at: string | null;
}): boolean {
  if (k.revoked_at) return false;
  if (k.expires_at && new Date(k.expires_at) < new Date()) return false;
  return true;
}

export function ApiKeysScreen() {
  const { t } = useTranslation('settings');
  const qc = useQueryClient();
  const keys = useQuery({
    queryKey: ['api-keys'],
    queryFn: () => apiKeysApi.list(),
  });

  const [name, setName] = useState('');
  const [expiresInDays, setExpiresInDays] = useState<string>('');
  // Holds the one-time plaintext after a successful create.
  const [justCreated, setJustCreated] = useState<ApiKeyCreateResponse | null>(null);

  const create = useMutation({
    mutationFn: () =>
      apiKeysApi.create({
        name: name.trim(),
        expires_in_days: expiresInDays ? Number.parseInt(expiresInDays, 10) : null,
      }),
    onSuccess: (resp) => {
      setJustCreated(resp);
      setName('');
      setExpiresInDays('');
      qc.invalidateQueries({ queryKey: ['api-keys'] });
    },
  });

  const revoke = useMutation({
    mutationFn: (id: string) => apiKeysApi.revoke(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['api-keys'] }),
  });

  const [pageRaw, setPage] = useState(0);
  const page = clampPage(pageRaw, keys.data?.length ?? 0);

  return (
    <div className="space-y-5">
      <PageHeader
        title={t('apiKeys.title')}
        subtitle={t('apiKeys.subtitle')}
        breadcrumb={
          <nav className="text-xs text-ink-500 mb-2">
            <Link to="/" className="hover:text-ink-900 dark:hover:text-ink-50">
              {t('items.workspaces', { ns: 'nav' })}
            </Link>
            <span className="mx-1">/</span>
            <span>{t('apiKeys.title')}</span>
          </nav>
        }
      />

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
              <div className="flex items-center justify-end gap-2">
                <button
                  className="btn-secondary"
                  onClick={() => {
                    navigator.clipboard?.writeText(justCreated.token);
                  }}
                >
                  {t('actions.copy', { ns: 'common' })}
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
                if (name.trim()) create.mutate();
              }}
              className="space-y-4"
            >
              <div>
                <label className="field" htmlFor="key-name">
                  {t('apiKeys.nameLabel')} <span className="text-danger-700 dark:text-danger-400">*</span>
                </label>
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
                <label className="field" htmlFor="key-expiry">
                  {t('apiKeys.expiryLabel')}
                </label>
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
              {create.error && <p className="error">{errorMessage(create.error)}</p>}
              <button
                type="submit"
                className="btn-primary"
                disabled={create.isPending || !name.trim()}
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
          {keys.error && <p className="error">{errorMessage(keys.error)}</p>}

          {keys.data && keys.data.length === 0 && (
            <div className="card text-sm text-ink-500">
              {t('apiKeys.empty')}
            </div>
          )}

          {keys.data && keys.data.length > 0 && (
            <div className="card p-0 overflow-hidden">
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead className="bg-white text-ink-500 dark:bg-ink-900">
                    <tr>
                      <th className="px-4 py-2 text-left font-medium">{t('fields.name', { ns: 'common' })}</th>
                      <th className="px-4 py-2 text-left font-medium">{t('apiKeys.prefixColumn')}</th>
                      <th className="px-4 py-2 text-left font-medium">{t('fields.status', { ns: 'common' })}</th>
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
                        <td className="px-4 py-2 font-medium text-ink-900 dark:text-ink-50">{k.name}</td>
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
                          {formatDate(k.expires_at, 'date')}
                        </td>
                        <td className="px-4 py-2 text-xs text-ink-500">
                          {formatDate(k.created_at, 'date')}
                        </td>
                        <td className="px-4 py-2 text-right">
                          {!k.revoked_at && (
                            <button
                              className="btn-ghost text-xs"
                              onClick={() => {
                                if (
                                  window.confirm(t('apiKeys.revokeConfirm', { name: k.name }))
                                ) {
                                  revoke.mutate(k.id);
                                }
                              }}
                              disabled={revoke.isPending}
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
        </section>
      </div>
    </div>
  );
}
