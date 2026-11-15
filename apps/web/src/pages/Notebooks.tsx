/**
 * /workspaces/:wsId/projects/:projectId/notebooks — Phase 8 notebook
 * list. Click into one to launch a JupyterLab session.
 *
 * The launcher is iframe-based — when a session starts in ``docker``
 * mode the manager returns a token-bearing URL that we drop straight
 * into the iframe. In ``local`` mode the API returns a
 * ``pycaret://local-notebook`` URL the iframe can't load; we render a
 * "backend unavailable" placeholder with a hint instead.
 */

import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { Trans, useTranslation } from 'react-i18next';
import { notebooksApi } from '@/api/endpoints';
import { BackButton } from '@/components/BackButton';
import { Dialog } from '@/components/Dialog';
import type { Notebook, NotebookSessionStart } from '@/api/types';
import { PageHeader } from '@/components/ui/PageHeader';
import { Pagination } from '@/components/ui/Pagination';
import { clampPage, paginate } from '@/components/ui/paginate';
import { EMPTY_VALUE, formatDateTime } from '@/i18n/format';

export function Notebooks() {
  const { t } = useTranslation('workspaces');
  const { projectId = '' } = useParams<{
    wsId: string;
    projectId: string;
  }>();
  const qc = useQueryClient();
  const [createOpen, setCreateOpen] = useState(false);
  const [newName, setNewName] = useState('');
  const [newKernel, setNewKernel] = useState('python3');
  const [activeSession, setActiveSession] = useState<NotebookSessionStart | null>(
    null,
  );

  const list = useQuery({
    queryKey: ['notebooks', 'for-project', projectId],
    queryFn: () => notebooksApi.forProject(projectId),
    enabled: !!projectId,
  });

  const create = useMutation({
    mutationFn: () =>
      notebooksApi.create(projectId, {
        name: newName.trim(),
        kernel: newKernel,
      }),
    onSuccess: () => {
      setCreateOpen(false);
      setNewName('');
      qc.invalidateQueries({ queryKey: ['notebooks', 'for-project', projectId] });
    },
  });

  const startSession = useMutation({
    mutationFn: (notebookId: string) => notebooksApi.startSession(notebookId),
    onSuccess: (data) => setActiveSession(data),
  });

  const [pageRaw, setPage] = useState(0);
  const page = clampPage(pageRaw, list.data?.length ?? 0);

  return (
    <div className="space-y-6">
      <PageHeader
        title={t('notebooks.title')}
        subtitle={t('notebooks.subtitle')}
        actions={
          <button type="button" className="btn-primary" onClick={() => setCreateOpen(true)}>
            {t('notebooks.newButton')}
          </button>
        }
        breadcrumb={<BackButton />}
      />

      {list.isLoading && <div className="card text-sm text-ink-500">{t('states.loading', { ns: 'common' })}</div>}
      {list.data && list.data.length === 0 && (
        <div className="rounded-xl border border-dashed border-ink-300 dark:border-ink-700 p-10 text-center">
          <h2 className="text-base font-semibold">{t('notebooks.emptyTitle')}</h2>
          <p className="mt-1 text-sm text-ink-500">
            {t('notebooks.emptyBody')}
          </p>
          <button
            type="button"
            className="btn-primary mt-5"
            onClick={() => setCreateOpen(true)}
          >
            {t('notebooks.newButton')}
          </button>
        </div>
      )}
      {list.data && list.data.length > 0 && (
        <div className="card overflow-hidden p-0">
          <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-white text-ink-500 dark:bg-ink-900 border-b border-ink-200 dark:border-ink-800">
              <tr>
                <th className="px-4 py-2 text-left font-medium">{t('fields.name', { ns: 'common' })}</th>
                <th className="px-4 py-2 text-left font-medium">{t('notebooks.kernel')}</th>
                <th className="px-4 py-2 text-left font-medium">{t('notebooks.modified')}</th>
                <th className="px-4 py-2 text-right font-medium" />
              </tr>
            </thead>
            <tbody>
              {paginate(list.data, page).map((n) => (
                <NotebookRow
                  key={n.id}
                  notebook={n}
                  isStarting={
                    startSession.isPending && startSession.variables === n.id
                  }
                  onLaunch={() => startSession.mutate(n.id)}
                />
              ))}
            </tbody>
          </table>
          </div>
        </div>
      )}
      <Pagination page={page} total={list.data?.length ?? 0} onPage={setPage} />

      <Dialog
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        title={t('notebooks.newButton')}
        size="sm"
      >
        <div className="space-y-3">
          <label className="field">
            <span className="muted small">{t('fields.name', { ns: 'common' })}</span>
            <input
              className="input w-full"
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              placeholder={t('notebooks.namePlaceholder')}
              autoFocus
            />
          </label>
          <label className="field">
            <span className="muted small">{t('notebooks.kernel')}</span>
            <select
              className="input w-full"
              value={newKernel}
              onChange={(e) => setNewKernel(e.target.value)}
            >
              <option value="python3">python3</option>
              <option value="ir">R (ir)</option>
              <option value="julia-1.9">Julia 1.9</option>
            </select>
          </label>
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
              disabled={!newName.trim() || create.isPending}
              onClick={() => create.mutate()}
            >
              {create.isPending ? t('notebooks.creating') : t('actions.create', { ns: 'common' })}
            </button>
          </div>
        </div>
      </Dialog>

      <NotebookSessionDialog
        session={activeSession}
        onClose={() => setActiveSession(null)}
      />
    </div>
  );
}

function NotebookRow({
  notebook,
  isStarting,
  onLaunch,
}: {
  notebook: Notebook;
  isStarting: boolean;
  onLaunch: () => void;
}) {
  const { t } = useTranslation('workspaces');
  return (
    <tr className="border-t border-ink-200 dark:border-ink-800 hover:bg-ink-50 dark:hover:bg-ink-950/40">
      <td className="px-4 py-2 font-medium">{notebook.name}</td>
      <td className="px-4 py-2 text-ink-700 dark:text-ink-300">
        <span className="pill-neutral">{notebook.kernel}</span>
      </td>
      <td className="px-4 py-2 text-xs text-ink-500">
        {notebook.last_modified_at
          ? formatDateTime(notebook.last_modified_at)
          : EMPTY_VALUE}
      </td>
      <td className="px-4 py-2 text-right">
        <button
          type="button"
          className="btn-secondary"
          onClick={onLaunch}
          disabled={isStarting}
        >
          {isStarting ? t('notebooks.starting') : t('notebooks.open')}
        </button>
      </td>
    </tr>
  );
}

function NotebookSessionDialog({
  session,
  onClose,
}: {
  session: NotebookSessionStart | null;
  onClose: () => void;
}) {
  const { t } = useTranslation('workspaces');
  const url = session?.url ?? '';
  const isLocalStub = url.startsWith('pycaret://');
  const externalUrl = useMemo(
    () => (isLocalStub ? null : url),
    [url, isLocalStub],
  );

  return (
    <Dialog
      open={session !== null}
      onClose={onClose}
      title={t('notebooks.sessionTitle', { id: session?.id.slice(0, 8) ?? '' })}
      size="lg"
    >
      {session === null ? null : isLocalStub ? (
        <div className="rounded-xl bg-ink-50 dark:bg-ink-950 p-6 text-sm space-y-2">
          <p className="font-semibold">{t('notebooks.backendUnavailableTitle')}</p>
          <p className="muted">
            <Trans
              t={t}
              i18nKey="notebooks.backendUnavailableBody"
              values={{ env: 'PYCARET_NOTEBOOK_BACKEND=local', backend: 'docker' }}
              components={{ code: <code /> }}
            />
          </p>
        </div>
      ) : (
        <div className="space-y-2">
          <p className="text-xs text-ink-500">
            <Trans
              t={t}
              i18nKey="notebooks.embeddedLink"
              components={{
                link: <a href={externalUrl ?? '#'} target="_blank" rel="noreferrer" className="underline" />,
              }}
            />
          </p>
          <iframe
            src={externalUrl ?? 'about:blank'}
            className="w-full h-[70vh] rounded-lg border border-ink-200 dark:border-ink-800"
            title={t('notebooks.iframeTitle')}
          />
        </div>
      )}
    </Dialog>
  );
}

// Helper to keep the BackButton link sane when this page is opened
// from the project detail page. Exported for unit tests.
// eslint-disable-next-line react-refresh/only-export-components
export function notebooksPathFor(wsId: string, projectId: string): string {
  return `/workspaces/${wsId}/projects/${projectId}/notebooks`;
}
