/**
 * /workspaces/:wsId/secrets — Phase 4 secret store.
 *
 * Encrypted-at-rest key/value pairs scoped to a workspace. Used by
 * Connections (DB passwords), Git repositories (PATs), and any future
 * driver that needs a credential.
 *
 * The plaintext value is never shown after creation — we display a
 * ``****abcd`` last4 hint instead. To rotate, delete + re-create.
 */

import { HelpLabel } from '@/components/ui/HelpLabel';
import { WithHelp } from '@/components/ui/HelpTip';
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { Trans, useTranslation } from 'react-i18next';
import { KeyRound } from 'lucide-react';
import { EmptyState } from '@/components/ui/EmptyState';
import { Dialog } from '@/components/Dialog';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { errorMessage } from '@/api/client';
import { secretsApi } from '@/api/endpoints';
import { SectionHeader } from '@/components/ui/SectionHeader';
import { Pagination } from '@/components/ui/Pagination';
import { clampPage, paginate } from '@/components/ui/paginate';
import { formatDate } from '@/i18n/format';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';

const KIND_OPTIONS = [
  { value: 'opaque', label: 'secrets.kinds.opaque' },
  { value: 'db_password', label: 'secrets.kinds.dbPassword' },
  { value: 'api_key', label: 'secrets.kinds.apiKey' },
  { value: 'git_pat', label: 'secrets.kinds.gitPat' },
  { value: 's3_secret', label: 'secrets.kinds.s3Secret' },
] as const;

export function Secrets() {
  const { t } = useTranslation('settings');
  const { wsId = '' } = useParams<{ wsId: string }>();
  const qc = useQueryClient();
  const [createOpen, setCreateOpen] = useState(false);
  const { canWrite } = useWorkspaceAccess(wsId);
  const [name, setName] = useState('');
  const [value, setValue] = useState('');
  const [kind, setKind] = useState('opaque');

  const list = useQuery({
    queryKey: ['secrets', wsId],
    queryFn: () => secretsApi.list(wsId),
    enabled: !!wsId,
  });

  const create = useMutation({
    mutationFn: () =>
      secretsApi.create(wsId, { name: name.trim(), value, kind }),
    onSuccess: () => {
      setCreateOpen(false);
      setName('');
      setValue('');
      setKind('opaque');
      qc.invalidateQueries({ queryKey: ['secrets', wsId] });
    },
  });

  const [removeTarget, setRemoveTarget] = useState<{ id: string; name: string } | null>(null);
  const remove = useMutation({
    mutationFn: (secretId: string) => secretsApi.delete(wsId, secretId),
    onSuccess: () => {
      setRemoveTarget(null);
      qc.invalidateQueries({ queryKey: ['secrets', wsId] });
    },
  });

  const kindLabel = (k: string) => {
    const opt = KIND_OPTIONS.find((o) => o.value === k);
    return opt ? t(opt.label) : k;
  };

  const [pageRaw, setPage] = useState(0);
  const page = clampPage(pageRaw, list.data?.length ?? 0);

  return (
    <div className="space-y-6">
      <SectionHeader title={<WithHelp id="platform.secret">{t('secrets.title')}</WithHelp>} description={t('secrets.subtitle')} action={
          canWrite ? (
            <button type="button" className="btn-primary" onClick={() => {
                create.reset();
                setCreateOpen(true);
              }}>
              {t('secrets.newButton')}
            </button>
          ) : undefined
        } />

      {list.isLoading && (
        <div className="card text-sm text-ink-500">{t('states.loading', { ns: 'common' })}</div>
      )}
      {list.data && list.data.length === 0 && (
        <EmptyState
          icon={KeyRound}
          title={t('secrets.emptyTitle')}
          description={t('secrets.emptyBody')}
          action={canWrite ? { label: t('secrets.newButton'), onClick: () => { create.reset(); setCreateOpen(true); } } : undefined}
        />
      )}
      {list.data && list.data.length > 0 && (
        <div className="card overflow-hidden p-0">
          <div className="overflow-x-auto table-scroll">
          <table className="w-full text-sm">
            <thead className="bg-white text-ink-500 dark:bg-ink-900 border-b border-ink-200 dark:border-ink-800">
              <tr>
                <th className="px-4 py-2 text-left font-medium">{t('fields.name', { ns: 'common' })}</th>
                <th className="px-4 py-2 text-left font-medium">{t('secrets.kindColumn')}</th>
                <th className="px-4 py-2 text-left font-medium">{t('secrets.valueColumn')}</th>
                <th className="px-4 py-2 text-left font-medium">{t('fields.created', { ns: 'common' })}</th>
                <th className="px-4 py-2 text-right" />
              </tr>
            </thead>
            <tbody>
              {paginate(list.data, page).map((s) => (
                <tr
                  key={s.id}
                  className="border-t border-ink-200 dark:border-ink-800 hover:bg-ink-50 dark:hover:bg-ink-950/40"
                >
                  <td className="px-4 py-2 font-medium">{s.name}</td>
                  <td className="px-4 py-2">
                    <span className="pill-neutral">{kindLabel(s.kind)}</span>
                  </td>
                  <td className="px-4 py-2 font-mono text-xs text-ink-500">
                    {s.last4 ? `••••${s.last4}` : '••••'}
                  </td>
                  <td className="px-4 py-2 text-xs text-ink-500">
                    {formatDate(s.created_at, 'date')}
                  </td>
                  <td className="px-4 py-2 text-right">
                    {canWrite && (
                      <button
                        type="button"
                        className="text-xs text-danger-700 dark:text-danger-400 hover:underline"
                        onClick={() => {
                          remove.reset();
                          setRemoveTarget({ id: s.id, name: s.name });
                        }}
                      >
                        {t('actions.delete', { ns: 'common' })}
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
      <Pagination page={page} total={list.data?.length ?? 0} onPage={setPage} />

      <ConfirmDialog
        open={!!removeTarget}
        title={t('secrets.deleteTitle')}
        body={t('secrets.deleteConfirm', { name: removeTarget?.name ?? '' })}
        confirmLabel={remove.isPending ? t('secrets.deleting') : t('actions.delete', { ns: 'common' })}
        pending={remove.isPending}
        error={remove.error ? errorMessage(remove.error) : undefined}
        onConfirm={() => removeTarget && remove.mutate(removeTarget.id)}
        onClose={() => setRemoveTarget(null)}
      />

      <Dialog
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        title={t('secrets.dialogTitle')}
        size="sm"
      >
        <div className="space-y-3">
          <label className="field">
            <span className="muted small">{t('fields.name', { ns: 'common' })}</span>
            <input
              className="input w-full"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder={t('secrets.namePlaceholder')}
              autoFocus
            />
          </label>
          <HelpLabel help="platform.secretKind" label={<span className="muted small">{t('secrets.kindLabel')}</span>} className="field">
            <select
              className="input w-full"
              value={kind}
              onChange={(e) => setKind(e.target.value)}
            >
              {KIND_OPTIONS.map((o) => (
                <option key={o.value} value={o.value}>
                  {t(o.label)}
                </option>
              ))}
            </select>
          </HelpLabel>
          <HelpLabel help="platform.secretValue" label={<span className="muted small">{t('secrets.valueLabel')}</span>} className="field">
            <input
              className="input w-full font-mono text-xs"
              type="password"
              value={value}
              onChange={(e) => setValue(e.target.value)}
              placeholder="••••••••"
            />
          </HelpLabel>
          <p className="muted small">
            <Trans
              t={t}
              i18nKey="secrets.storageHint"
              values={{ last4: value.slice(-4) }}
              components={{ code: <code /> }}
            />
          </p>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              className="btn-secondary"
              onClick={() => setCreateOpen(false)}
            >
              {t('actions.cancel', { ns: 'common' })}
            </button>
            <button
              type="button"
              className="btn-primary"
              disabled={!name.trim() || !value || create.isPending}
              onClick={() => create.mutate()}
            >
              {create.isPending ? t('states.saving', { ns: 'common' }) : t('actions.save', { ns: 'common' })}
            </button>
          </div>
          {create.error && (
            <p className="text-xs text-danger-700 dark:text-danger-400">
              {errorMessage(create.error)}
            </p>
          )}
        </div>
      </Dialog>
    </div>
  );
}
