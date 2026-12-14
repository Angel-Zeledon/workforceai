/**
 * /workspaces/:wsId/projects/:projectId/notebooks — Phase 8 notebook
 * list. Click into one to launch a JupyterLab session.
 *
 * The launcher is iframe-based — when a session starts in ``docker``
 * mode the manager returns a token-bearing URL that we drop straight
 * into the iframe. In ``local`` mode the API returns a
 * ``pycaret://local-notebook`` URL the iframe can't load; we render a
 * "backend unavailable" placeholder instead.
 *
 * A session is a container, so the page owns its lifetime: it sends a
 * heartbeat while the dialog is open and stops the session when the
 * dialog closes (the idle timeout is only the safety net).
 */

import { HelpLabel } from '@/components/ui/HelpLabel';
import { useEffect, useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useNavigate, useParams } from 'react-router-dom';
import { FileCode, Plus, Square, Trash2 } from 'lucide-react';
import { Trans, useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { notebooksApi } from '@/api/endpoints';
import { restGapsApi } from '@/api/restGaps';
import { Dialog } from '@/components/Dialog';
import type { Notebook, NotebookSessionStart } from '@/api/types';
import { Button } from '@/components/ui/Button';
import { LiteLimitsBanner } from '@/components/notebooks/LiteLimitsBanner';
import { OverflowMenu } from '@/components/ui/OverflowMenu';
import { PageHeader } from '@/components/ui/PageHeader';
import { WithHelp } from '@/components/ui/HelpTip';
import { Pagination } from '@/components/ui/Pagination';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { clampPage, paginate } from '@/components/ui/paginate';
import { useProjectAccess } from '@/hooks/useProjectAccess';
import { currentLanguage } from '@/i18n';
import { TEMPLATE_IDS, templateNotebook, type TemplateId } from '@/notebooks/templates';
import { useNotebookRuntime } from '@/notebooks/useNotebookRuntime';
import { EMPTY_VALUE, formatDateTime } from '@/i18n/format';

/** How often an open session tells the server it is still in use. */
export const HEARTBEAT_MS = 30_000;

export function Notebooks() {
  const { t } = useTranslation('workspaces');
  const navigate = useNavigate();
  const runtime = useNotebookRuntime();
  const lite = runtime.lite;
  const [template, setTemplate] = useState<TemplateId>('blank');
  const { wsId = '', projectId = '' } = useParams<{
    wsId: string;
    projectId: string;
  }>();
  const qc = useQueryClient();
  const { canEdit } = useProjectAccess(projectId);
  const [createOpen, setCreateOpen] = useState(false);
  const [newName, setNewName] = useState('');
  const [newKernel, setNewKernel] = useState('python3');
  const [activeSession, setActiveSession] = useState<NotebookSessionStart | null>(
    null,
  );
  const [stopError, setStopError] = useState<string | null>(null);

  const list = useQuery({
    queryKey: ['notebooks', 'for-project', projectId],
    queryFn: () => notebooksApi.forProject(projectId),
    enabled: !!projectId,
  });

  const openEditor = (notebookId: string) =>
    navigate(`/workspaces/${wsId}/projects/${projectId}/notebooks/${notebookId}`);

  const create = useMutation({
    mutationFn: async () => {
      const nb = await notebooksApi.create(projectId, {
        name: newName.trim(),
        kernel: lite ? 'python' : newKernel,
      });
      if (lite) {
        await notebooksApi.saveContent(nb.id, templateNotebook(template, currentLanguage()), null);
      }
      return nb;
    },
    onSuccess: (nb) => {
      setCreateOpen(false);
      setNewName('');
      void qc.invalidateQueries({ queryKey: ['notebooks', 'for-project', projectId] });
      if (lite) openEditor(nb.id);
    },
  });

  const startSession = useMutation({
    mutationFn: (notebookId: string) => notebooksApi.startSession(notebookId),
    onSuccess: (data) => {
      setStopError(null);
      setActiveSession(data);
    },
  });

  const remove = useMutation({
    mutationFn: (notebookId: string) => notebooksApi.delete(notebookId),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['notebooks', 'for-project', projectId] });
    },
  });

  const stop = useMutation({
    mutationFn: (sessionId: string) => notebooksApi.stopSession(sessionId),
    onError: () => setStopError(t('notebooks.stopFailed')),
  });

  const closeSession = () => {
    const s = activeSession;
    setActiveSession(null);
    if (s) stop.mutate(s.id);
  };

  const [pageRaw, setPage] = useState(0);
  const page = clampPage(pageRaw, list.data?.length ?? 0);

  const openCreate = () => {
    create.reset();
    setCreateOpen(true);
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title={t('notebooks.title')}
        meta={
          <WithHelp id="data.notebook">
            {lite ? t('notebooks.lite.subtitle') : t('notebooks.subtitle')}
          </WithHelp>
        }
        secondary={[{ label: t('servers.link', { ns: 'nbservers' }), to: `/workspaces/${wsId}/notebook-servers` }]}
        primary={
          canEdit ? { label: t('notebooks.newButton'), icon: Plus, onClick: openCreate } : undefined
        }
      />

      {lite && <LiteLimitsBanner workspaceId={wsId} sampleMb={Math.round(runtime.sampleMaxBytes / (1024 * 1024))} />}
      {!canEdit && (
        <p className="text-sm text-ink-500 dark:text-ink-400">
          {lite ? t('notebooks.lite.viewerNote') : t('notebooks.viewerNote')}
        </p>
      )}
      {list.isLoading && <div className="card text-sm text-ink-500">{t('states.loading', { ns: 'common' })}</div>}
      {list.isError && (
        <RetryErrorCard
          title={t('notebooks.listFailed')}
          error={list.error}
          onRetry={() => void list.refetch()}
        />
      )}
      {startSession.isError && (
        <div role="alert" className="text-sm text-danger-700 dark:text-danger-400">
          {t('notebooks.startFailed')}: {errorMessage(startSession.error)}
        </div>
      )}
      {remove.isError && (
        <div role="alert" className="text-sm text-danger-700 dark:text-danger-400">
          {t('notebooks.deleteFailed')}: {errorMessage(remove.error)}
        </div>
      )}
      {stopError && (
        <div role="alert" className="text-sm text-danger-700 dark:text-danger-400">
          {stopError}
        </div>
      )}
      {list.data && list.data.length === 0 && (
        <div className="rounded-xl border border-dashed border-ink-300 p-10 text-center dark:border-ink-700">
          <h2 className="text-base font-semibold">{t('notebooks.emptyTitle')}</h2>
          <p className="mt-1 text-sm text-ink-500">{t('notebooks.emptyBody')}</p>
          {canEdit && (
            <button type="button" className="btn-primary mt-5" onClick={openCreate}>
              {t('notebooks.newButton')}
            </button>
          )}
        </div>
      )}
      {list.data && list.data.length > 0 && (
        <div className="card overflow-hidden p-0">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="border-b border-ink-200 bg-white text-ink-500 dark:border-ink-800 dark:bg-ink-900">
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
                    canEdit={canEdit}
                    lite={lite}
                    onLive={runtime.collab ? () => navigate(`/workspaces/${wsId}/projects/${projectId}/notebooks/${n.id}/live`) : undefined}
                    isStarting={startSession.isPending && startSession.variables === n.id}
                    onLaunch={() => (lite ? openEditor(n.id) : startSession.mutate(n.id))}
                    onDelete={() => remove.mutate(n.id)}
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
          <HelpLabel help="data.nbName" label={<span className="muted small">{t('fields.name', { ns: 'common' })}</span>} className="field">
            
            <input
              className="input w-full"
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              placeholder={t('notebooks.namePlaceholder')}
              autoFocus
            />
          </HelpLabel>
          {lite && (
            <HelpLabel help="data.nbTemplate" label={<span className="muted small">{t('notebooks.lite.template')}</span>} className="field">
              
              <select
                className="input w-full"
                value={template}
                onChange={(e) => setTemplate(e.target.value as TemplateId)}
              >
                {TEMPLATE_IDS.map((id) => (
                  <option key={id} value={id}>
                    {t(`notebooks.lite.templates.${id}`)}
                  </option>
                ))}
              </select>
            </HelpLabel>
          )}
          {lite && <p className="text-xs text-ink-500">{t('notebooks.lite.privacyNote')}</p>}
          {!lite && (
          <HelpLabel help="data.nbKernel" label={<span className="muted small">{t('notebooks.kernel')}</span>} className="field">
            
            <select
              className="input w-full"
              value={newKernel}
              onChange={(e) => setNewKernel(e.target.value)}
            >
              <option value="python3">python3</option>
              <option value="ir">R (ir)</option>
              <option value="julia-1.9">Julia 1.9</option>
            </select>
          </HelpLabel>
          )}
          {create.isError && (
            <div role="alert" className="text-sm text-danger-700 dark:text-danger-400">
              {t('notebooks.createFailed')}: {errorMessage(create.error)}
            </div>
          )}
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

      {!lite && (
      <NotebookSessionDialog
        session={activeSession}
        stopping={stop.isPending}
        onClose={closeSession}
      />
      )}
    </div>
  );
}

function NotebookRow({
  notebook,
  canEdit,
  lite,
  onLive,
  isStarting,
  onLaunch,
  onDelete,
}: {
  notebook: Notebook;
  canEdit: boolean;
  lite: boolean;
  /** Set when live co-editing is on: opens the shared view. */
  onLive?: () => void;
  isStarting: boolean;
  onLaunch: () => void;
  onDelete: () => void;
}) {
  const { t } = useTranslation('workspaces');
  return (
    <tr className="border-t border-ink-200 hover:bg-ink-50 dark:border-ink-800 dark:hover:bg-ink-950/40">
      <td className="px-4 py-2 font-medium">{notebook.name}</td>
      <td className="px-4 py-2 text-ink-700 dark:text-ink-300">
        <span className="pill-neutral">
          {notebook.kernel === 'python' ? t('notebooks.lite.kernelName') : notebook.kernel}
        </span>
      </td>
      <td className="px-4 py-2 text-xs text-ink-500">
        {notebook.last_modified_at ? formatDateTime(notebook.last_modified_at) : EMPTY_VALUE}
      </td>
      <td className="px-4 py-2 text-right">
        {(canEdit || lite) && (
          <div className="flex items-center justify-end gap-2">
            <button
              type="button"
              className="btn-secondary"
              onClick={onLaunch}
              disabled={isStarting}
            >
              {isStarting ? t('notebooks.starting') : t('notebooks.open')}
            </button>
            {onLive && (
              <button type="button" className="btn-secondary" onClick={onLive}>
                {t('notebooks.collab.open')}
              </button>
            )}
            {(canEdit || !lite) && (
            <OverflowMenu
              aria-label={t('notebooks.rowMenu')}
              items={[
                ...(lite
                  ? []
                  : [
                      {
                        label: t('exportScript', { ns: 'restgaps' }),
                        icon: FileCode,
                        onSelect: () => void exportScript(notebook),
                      },
                    ]),
                ...(canEdit
                  ? [
                      {
                        label: t('notebooks.delete'),
                        icon: Trash2,
                        destructive: true,
                        onSelect: onDelete,
                        confirm: {
                          title: t('notebooks.deleteTitle'),
                          body: t('notebooks.deleteBody'),
                          confirmLabel: t('actions.delete', { ns: 'common' }),
                        },
                      },
                    ]
                  : []),
              ]}
            />
            )}
          </div>
        )}
      </td>
    </tr>
  );
}

/** Download the code cells of a notebook as a plain Python script. */
async function exportScript(nb: Notebook): Promise<void> {
  const text = await restGapsApi.notebookScript(nb.id);
  const url = URL.createObjectURL(new Blob([text], { type: 'text/x-python' }));
  const a = document.createElement('a');
  a.href = url;
  a.download = `${nb.name.replace(/\.ipynb$/i, '') || 'notebook'}.py`;
  a.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function NotebookSessionDialog({
  session,
  stopping,
  onClose,
}: {
  session: NotebookSessionStart | null;
  stopping: boolean;
  onClose: () => void;
}) {
  const { t } = useTranslation('workspaces');
  const url = session?.url ?? '';
  const isLocalStub = url.startsWith('pycaret://');
  const externalUrl = useMemo(
    () => (isLocalStub ? null : url),
    [url, isLocalStub],
  );

  // Keep the container alive while the dialog is open; a failed beat is
  // harmless (the next one retries, and the server's idle timeout is the backstop).
  const sessionId = session?.id;
  useEffect(() => {
    if (!sessionId) return;
    const timer = window.setInterval(() => {
      notebooksApi.heartbeat(sessionId).catch(() => undefined);
    }, HEARTBEAT_MS);
    return () => window.clearInterval(timer);
  }, [sessionId]);

  return (
    <Dialog
      open={session !== null}
      onClose={onClose}
      title={t('notebooks.sessionTitle', { id: session?.id.slice(0, 8) ?? '' })}
      size="lg"
      footer={
        <div className="flex justify-end">
          <Button icon={Square} onClick={onClose} disabled={stopping}>
            {stopping ? t('notebooks.stopping') : t('notebooks.stopSession')}
          </Button>
        </div>
      }
    >
      {session === null ? null : isLocalStub ? (
        <div className="space-y-2 rounded-xl bg-ink-50 p-6 text-sm dark:bg-ink-950">
          <p className="font-semibold">{t('notebooks.backendUnavailableTitle')}</p>
          <p className="muted">{t('notebooks.backendUnavailableBody')}</p>
          <details className="text-xs text-ink-500 dark:text-ink-400">
            <summary className="cursor-pointer">{t('notebooks.adminSummary')}</summary>
            <p className="mt-2">
              <Trans
                t={t}
                i18nKey="notebooks.adminDetail"
                values={{ env: 'PYCARET_NOTEBOOK_BACKEND=local', backend: 'docker' }}
                components={{ code: <code /> }}
              />
            </p>
          </details>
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
            className="h-[70vh] w-full rounded-lg border border-ink-200 dark:border-ink-800"
            title={t('notebooks.iframeTitle')}
          />
        </div>
      )}
    </Dialog>
  );
}

// Path of this page for a project. Exported for unit tests.
// eslint-disable-next-line react-refresh/only-export-components
export function notebooksPathFor(wsId: string, projectId: string): string {
  return `/workspaces/${wsId}/projects/${projectId}/notebooks`;
}
