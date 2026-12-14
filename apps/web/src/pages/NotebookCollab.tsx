/**
 * /workspaces/:wsId/projects/:projectId/notebooks/:notebookId/live — a notebook edited by several
 * people at once: shared cells, who is here, comments on cells, saved versions.
 *
 * It edits the notebook document (cells and text). Running cells stays where it was: in the
 * notebook's own server session, or in the browser notebook, which can also join the same live
 * document from its page (see `collab/bridgeSync.ts`). A saved version is what both open and what
 * jobs run.
 */

import { useMemo, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowLeft } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { Link, useParams } from 'react-router-dom';
import { errorMessage } from '@/api/client';
import { collabApi, notebooksApi } from '@/api/endpoints';
import { CollabBar } from '@/components/collab/CollabBar';
import { CollabCells, useDocCells } from '@/components/collab/CollabCells';
import { CommentsPanel, useCollabComments } from '@/components/collab/CommentsPanel';
import { VersionsDrawer } from '@/components/notebooks/VersionsDrawer';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { firstLine, toIpynb } from '@/collab/model';
import { useCollab, useCollabStatus } from '@/collab/useCollab';
import { HelpTip } from '@/components/ui/HelpTip';

export function NotebookCollab() {
  const { t } = useTranslation('workspaces');
  const qc = useQueryClient();
  const {
    wsId = '',
    projectId = '',
    notebookId = '',
  } = useParams<{ wsId: string; projectId: string; notebookId: string }>();
  const meta = useQuery({
    queryKey: ['notebooks', 'one', notebookId],
    queryFn: () => notebooksApi.get(notebookId),
    enabled: !!notebookId,
  });
  const status = useCollabStatus(notebookId);
  const enabled = status.data?.enabled === true;

  const [saving, setSaving] = useState(false);
  const [note, setNote] = useState<{ kind: 'ok' | 'error'; text: string } | null>(null);
  const [versionsOpen, setVersionsOpen] = useState(false);
  const [commentsOpen, setCommentsOpen] = useState(true);
  const [selected, setSelected] = useState<string | null>(null);

  const collab = useCollab({
    notebookId,
    enabled,
    seed: async () => (await notebooksApi.content(notebookId)).content,
    autosaveSeconds: status.data?.limits.autosave_seconds,
    autosave: async () => {
      if (collab.doc) await collabApi.snapshot(notebookId, toIpynb(collab.doc), 'autosave');
    },
  });
  const cells = useDocCells(collab.doc);
  const comments = useCollabComments(notebookId, collab.commentsTick);
  const counts = useMemo(() => {
    const out: Record<string, number> = {};
    for (const c of comments.data?.items ?? []) if (!c.parent_id && !c.resolved) out[c.cell_id] = (out[c.cell_id] ?? 0) + 1;
    return out;
  }, [comments.data]);
  const cellInfos = useMemo(
    () => cells.map((c, index) => ({ id: c.id, index, firstLine: firstLine(c.source) })),
    [cells],
  );

  const back = `/workspaces/${wsId}/projects/${projectId}/notebooks`;
  const canEdit = collab.role === 'editor' && collab.status !== 'denied';

  const save = async () => {
    if (!collab.doc) return;
    setSaving(true);
    setNote(null);
    try {
      const r = await collabApi.snapshot(notebookId, toIpynb(collab.doc), 'live co-editing');
      setNote({
        kind: 'ok',
        text: r.changed ? t('notebooks.collab.savedVersion', { version: r.version }) : t('notebooks.collab.nothingNew'),
      });
      void qc.invalidateQueries({ queryKey: ['notebook-versions', notebookId] });
    } catch (e) {
      setNote({ kind: 'error', text: errorMessage(e) });
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <Link to={back} className="btn-ghost inline-flex items-center gap-1">
          <ArrowLeft className="h-4 w-4" aria-hidden />
          {t('notebooks.collab.back')}
        </Link>
        <h1 className="text-xl font-semibold">{meta.data?.name ?? t('notebooks.collab.title')}</h1>
        <span className="inline-flex items-center gap-1 text-sm text-ink-500">
          {t('notebooks.collab.title')}
          <HelpTip id="workspace.collabLive" />
        </span>
      </div>

      {meta.isError && <RetryErrorCard error={meta.error} onRetry={() => void meta.refetch()} />}
      {status.isError && <RetryErrorCard error={status.error} onRetry={() => void status.refetch()} />}

      {status.data && !enabled && (
        <section className="card space-y-1" role="status">
          <h2 className="text-base font-semibold">{t('notebooks.collab.off')}</h2>
          <p className="text-sm text-ink-600 dark:text-ink-300">{t('notebooks.collab.offHint')}</p>
        </section>
      )}

      {enabled && (
        <>
          <CollabBar
            status={collab.status}
            role={collab.role}
            capped={collab.capped}
            peers={collab.peers}
            me={collab.me}
            saving={saving}
            commentCount={Object.values(counts).reduce((a, b) => a + b, 0)}
            commentsOpen={commentsOpen}
            onSave={() => void save()}
            onVersions={() => setVersionsOpen(true)}
            onToggleComments={() => setCommentsOpen((v) => !v)}
          />
          {note && (
            <p role={note.kind === 'error' ? 'alert' : 'status'} className={note.kind === 'error' ? 'text-danger-700 dark:text-danger-400' : 'text-sm'}>
              {note.text}
            </p>
          )}
          {collab.status === 'denied' && (
            <p role="alert" className="text-danger-700 dark:text-danger-400">
              {t('notebooks.collab.status.denied')}
            </p>
          )}
          <div className={`grid gap-4 ${commentsOpen ? 'lg:grid-cols-[minmax(0,1fr)_22rem]' : ''}`}>
            {collab.doc ? (
              <CollabCells
                doc={collab.doc}
                peers={collab.peers}
                canEdit={canEdit}
                selected={selected}
                commentCounts={counts}
                onSelect={(id) => {
                  setSelected(id);
                  collab.setPresence({ cell: id });
                }}
                onPresence={collab.setPresence}
              />
            ) : (
              <p className="text-sm text-ink-500">{t('notebooks.collab.status.connecting')}</p>
            )}
            {commentsOpen && (
              <CommentsPanel
                notebookId={notebookId}
                canWrite={collab.role === 'editor'}
                cells={cellInfos}
                selected={selected}
                onSelect={setSelected}
                tick={collab.commentsTick}
              />
            )}
          </div>
          <VersionsDrawer
            notebookId={notebookId}
            open={versionsOpen}
            canEdit={canEdit}
            onClose={() => setVersionsOpen(false)}
            restoreFn={(v) => collabApi.restore(notebookId, v)}
          />
        </>
      )}
    </div>
  );
}
