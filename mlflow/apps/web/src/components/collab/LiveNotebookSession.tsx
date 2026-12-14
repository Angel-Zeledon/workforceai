/**
 * Live co-editing for a browser notebook: joins the notebook's shared document and keeps the page's
 * cells in step with it (see `collab/bridgeSync.ts`). Mounted only while the person has live editing
 * on; unmounting stops the sync and leaves the notebook as it is on screen.
 */

import { useEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { collabApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { createBridgeSync, type BridgeSync } from '@/collab/bridgeSync';
import { firstLine } from '@/collab/model';
import { useCollab } from '@/collab/useCollab';
import type { BridgeClient } from '@/notebooks/bridgeClient';
import { CollabBar } from './CollabBar';
import { useDocCells } from './CollabCells';
import { CommentsPanel, useCollabComments } from './CommentsPanel';
import { VersionsDrawer } from '@/components/notebooks/VersionsDrawer';
import { useQueryClient } from '@tanstack/react-query';

export function LiveNotebookSession({
  notebookId,
  client,
  file,
  autosaveSeconds,
  onRestored,
}: {
  notebookId: string;
  client: BridgeClient;
  /** Drive path of the open notebook, read when needed (it changes on every load). */
  file: () => string;
  autosaveSeconds?: number;
  onRestored?: () => void;
}) {
  const { t } = useTranslation('workspaces');
  const qc = useQueryClient();
  const [saving, setSaving] = useState(false);
  const [note, setNote] = useState<{ kind: 'ok' | 'error'; text: string } | null>(null);
  const [versionsOpen, setVersionsOpen] = useState(false);
  const [commentsOpen, setCommentsOpen] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const syncRef = useRef<BridgeSync | null>(null);
  const roleRef = useRef<'editor' | 'viewer'>('viewer');

  const exportParsed = async () => JSON.parse(await client.exportNotebook(file())) as Record<string, unknown>;

  const collab = useCollab({
    notebookId,
    enabled: true,
    seed: exportParsed,
    autosaveSeconds,
    autosave: async () => {
      await collabApi.snapshot(notebookId, await exportParsed(), 'autosave');
    },
  });
  roleRef.current = collab.role;
  const setPresenceRef = useRef(collab.setPresence);
  setPresenceRef.current = collab.setPresence;

  // One sync per shared document (a reset replaces the document).
  const doc = collab.doc;
  useEffect(() => {
    if (!doc) return undefined;
    const sync = createBridgeSync({
      client,
      file,
      doc: () => doc,
      canWrite: () => roleRef.current === 'editor',
      onCursor: (p) => {
        if (p?.cell) setSelected(p.cell);
        setPresenceRef.current(p);
      },
    });
    syncRef.current = sync;
    void sync.start().catch((e) => setNote({ kind: 'error', text: errorMessage(e) }));
    return () => {
      sync.stop();
      syncRef.current = null;
    };
    // `file` and `client` are stable for the lifetime of this component.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [doc]);

  useEffect(() => {
    syncRef.current?.setPeers(collab.peers);
  }, [collab.peers]);

  const cells = useDocCells(doc);
  const comments = useCollabComments(notebookId, collab.commentsTick);
  const open = useMemo(
    () => (comments.data?.items ?? []).filter((c) => !c.parent_id && !c.resolved).length,
    [comments.data],
  );
  const infos = useMemo(() => cells.map((c, index) => ({ id: c.id, index, firstLine: firstLine(c.source) })), [cells]);

  const save = async () => {
    setSaving(true);
    setNote(null);
    try {
      const r = await collabApi.snapshot(notebookId, await exportParsed(), 'live co-editing');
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
    <div className="space-y-2">
      <CollabBar
        status={collab.status}
        role={collab.role}
        capped={collab.capped}
        peers={collab.peers}
        me={collab.me}
        saving={saving}
        commentCount={open}
        commentsOpen={commentsOpen}
        onSave={() => void save()}
        onVersions={() => setVersionsOpen(true)}
        onToggleComments={() => setCommentsOpen((v) => !v)}
      />
      {note && (
        <p role={note.kind === 'error' ? 'alert' : 'status'} className={note.kind === 'error' ? 'text-sm text-danger-700 dark:text-danger-400' : 'text-sm'}>
          {note.text}
        </p>
      )}
      {commentsOpen && (
        <CommentsPanel
          notebookId={notebookId}
          canWrite={collab.role === 'editor'}
          cells={infos}
          selected={selected}
          onSelect={setSelected}
          tick={collab.commentsTick}
        />
      )}
      <VersionsDrawer
        notebookId={notebookId}
        open={versionsOpen}
        canEdit={collab.role === 'editor'}
        onClose={() => setVersionsOpen(false)}
        restoreFn={(v) => collabApi.restore(notebookId, v)}
        onRestored={onRestored}
      />
    </div>
  );
}
