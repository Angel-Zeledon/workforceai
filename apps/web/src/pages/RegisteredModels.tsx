/**
 * /workspaces/:wsId/models — Phase 7 model registry list.
 *
 * Sister page to ``/workspaces/:wsId/models/:id`` for version
 * history. Lists every RegisteredModel in the workspace with a
 * "current version" pill (production / staging / archived).
 */

import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { BackButton } from '@/components/BackButton';
import { Dialog } from '@/components/Dialog';
import { PageHeader } from '@/components/ui/PageHeader';
import { Pagination } from '@/components/ui/Pagination';
import { clampPage, paginate } from '@/components/ui/paginate';
import { registryApi } from '@/api/endpoints';
import { Boxes } from 'lucide-react';
import { EmptyState } from '@/components/ui/EmptyState';
import { EMPTY_VALUE, formatDate } from '@/i18n/format';

export function RegisteredModels() {
  const { t } = useTranslation('models');
  const { wsId = '' } = useParams<{ wsId: string }>();
  const qc = useQueryClient();
  const [newOpen, setNewOpen] = useState(false);
  const { canWrite } = useWorkspaceAccess(wsId);
  const [rawPage, setPage] = useState(0);
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');

  const list = useQuery({
    queryKey: ['registered-models', wsId],
    queryFn: () => registryApi.list(wsId),
    enabled: !!wsId,
  });
  const page = clampPage(rawPage, list.data?.length ?? 0);

  const create = useMutation({
    mutationFn: () =>
      registryApi.create(wsId, {
        name: name.trim(),
        description: description.trim() || undefined,
      }),
    onSuccess: () => {
      setNewOpen(false);
      setName('');
      setDescription('');
      qc.invalidateQueries({ queryKey: ['registered-models', wsId] });
    },
  });

  return (
    <div className="space-y-5">
      <PageHeader
        breadcrumb={<BackButton />}
        title={t('registeredModels.title')}
        subtitle={t('registeredModels.subtitle')}
        actions={
          canWrite ? (
            <button type="button" className="btn-primary" onClick={() => setNewOpen(true)}>
              {t('registeredModels.newModel')}
            </button>
          ) : undefined
        }
      />

      {list.isLoading && (
        <div className="card text-sm text-ink-500">{t('states.loading', { ns: 'common' })}</div>
      )}
      {list.data && list.data.length === 0 && (
        <EmptyState
          icon={Boxes}
          title={t('registeredModels.emptyTitle')}
          description={t('registeredModels.emptyBody')}
          action={
            canWrite
              ? { label: t('registeredModels.newModel'), onClick: () => setNewOpen(true) }
              : undefined
          }
        />
      )}
      {list.data && list.data.length > 0 && (
        <div className="card overflow-hidden p-0">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-white text-ink-500 dark:bg-ink-900 border-b border-ink-200 dark:border-ink-800">
                <tr>
                  <th className="px-4 py-2 text-left font-medium">{t('fields.name', { ns: 'common' })}</th>
                  <th className="px-4 py-2 text-left font-medium">
                    {t('fields.description', { ns: 'common' })}
                  </th>
                  <th className="px-4 py-2 text-left font-medium">
                    {t('registeredModels.currentVersion')}
                  </th>
                  <th className="px-4 py-2 text-left font-medium">{t('fields.created', { ns: 'common' })}</th>
                  <th className="px-4 py-2 text-right" />
                </tr>
              </thead>
              <tbody>
                {paginate(list.data, page).map((m) => (
                  <tr
                    key={m.id}
                    className="border-t border-ink-200 dark:border-ink-800 hover:bg-ink-50 dark:hover:bg-ink-950/40"
                  >
                    <td className="px-4 py-2 font-medium">
                      <Link
                        to={`/workspaces/${wsId}/models/${m.id}`}
                        className="hover:underline"
                      >
                        {m.name}
                      </Link>
                    </td>
                    <td className="px-4 py-2 text-ink-700 dark:text-ink-300">
                      {m.description ?? <span className="text-ink-500 dark:text-ink-400">—</span>}
                    </td>
                    <td className="px-4 py-2">
                      {m.current_version_id ? (
                        <code className="text-xs">
                          {m.current_version_id.slice(0, 8)}…
                        </code>
                      ) : (
                        <span className="text-ink-500 dark:text-ink-400">—</span>
                      )}
                    </td>
                    <td className="px-4 py-2 text-xs text-ink-500">
                      {m.created_at ? formatDate(m.created_at, 'date') : EMPTY_VALUE}
                    </td>
                    <td className="px-4 py-2 text-right">
                      <Link
                        to={`/workspaces/${wsId}/models/${m.id}`}
                        className="text-accent-700 hover:text-accent-800 dark:text-accent-300"
                      >
                        {t('registeredModels.open')}
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pagination
            page={page}
            total={list.data.length}
            onPage={setPage}
            className="border-t border-ink-200 dark:border-ink-800 px-4 py-2"
          />
        </div>
      )}

      <Dialog
        open={newOpen}
        onClose={() => setNewOpen(false)}
        title={t('registeredModels.newDialogTitle')}
        size="sm"
      >
        <div className="space-y-3">
          <label className="field">
            <span className="muted small">{t('fields.name', { ns: 'common' })}</span>
            <input
              className="input w-full"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder={t('registeredModels.namePlaceholder')}
              autoFocus
            />
          </label>
          <label className="field">
            <span className="muted small">{t('registeredModels.descriptionLabel')}</span>
            <textarea
              className="input w-full"
              rows={3}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
            />
          </label>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              className="btn-secondary"
              onClick={() => setNewOpen(false)}
            >
              {t('actions.cancel', { ns: 'common' })}
            </button>
            <button
              type="button"
              className="btn-primary"
              disabled={!name.trim() || create.isPending}
              onClick={() => create.mutate()}
            >
              {create.isPending ? t('registeredModels.submitting') : t('registeredModels.submit')}
            </button>
          </div>
        </div>
      </Dialog>
    </div>
  );
}
