/** Threads of comments on the notebook's cells: read, reply, resolve, edit, delete. */

import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Check, RotateCcw, Trash2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { collabApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import type { CollabComment } from '@/api/types';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';
import { formatDateTime } from '@/i18n/format';

type Filter = 'open' | 'resolved' | 'all';

export interface CellInfo {
  id: string;
  index: number;
  firstLine: string;
}

// eslint-disable-next-line react-refresh/only-export-components
export const commentsKey = (notebookId: string) => ['collab', 'comments', notebookId] as const;

// eslint-disable-next-line react-refresh/only-export-components
export function useCollabComments(notebookId: string, tick: number) {
  return useQuery({
    queryKey: [...commentsKey(notebookId), tick],
    queryFn: () => collabApi.comments(notebookId),
    enabled: !!notebookId,
  });
}

function who(c: CollabComment): string {
  return c.author?.display_name || c.author?.email || '—';
}

export function CommentsPanel({
  notebookId,
  canWrite,
  cells,
  selected,
  onSelect,
  tick,
}: {
  notebookId: string;
  canWrite: boolean;
  cells: CellInfo[];
  selected: string | null;
  onSelect: (cellId: string) => void;
  tick: number;
}) {
  const { t } = useTranslation('workspaces');
  const qc = useQueryClient();
  const list = useCollabComments(notebookId, tick);
  const [filter, setFilter] = useState<Filter>('open');
  const [draft, setDraft] = useState('');
  const [error, setError] = useState<string | null>(null);

  const refresh = () => void qc.invalidateQueries({ queryKey: commentsKey(notebookId) });
  const fail = (e: unknown) => setError(errorMessage(e));
  const create = useMutation({
    mutationFn: (v: { cell_id: string; body: string; parent_id?: string; quote?: string }) =>
      collabApi.comment(notebookId, v),
    onSuccess: () => {
      setError(null);
      refresh();
    },
    onError: fail,
  });
  const patch = useMutation({
    mutationFn: (v: { id: string; body?: string; resolved?: boolean }) =>
      collabApi.editComment(notebookId, v.id, { body: v.body, resolved: v.resolved }),
    onSuccess: () => {
      setError(null);
      refresh();
    },
    onError: fail,
  });
  const remove = useMutation({
    mutationFn: (id: string) => collabApi.deleteComment(notebookId, id),
    onSuccess: refresh,
    onError: fail,
  });

  const threads = useMemo(() => {
    const items = list.data?.items ?? [];
    const replies = new Map<string, CollabComment[]>();
    for (const c of items) if (c.parent_id) replies.set(c.parent_id, [...(replies.get(c.parent_id) ?? []), c]);
    return items
      .filter((c) => !c.parent_id)
      .filter((c) => (filter === 'all' ? true : filter === 'resolved' ? c.resolved : !c.resolved))
      .map((root) => ({ root, replies: replies.get(root.id) ?? [] }));
  }, [list.data, filter]);

  const cellInfo = (id: string) => cells.find((c) => c.id === id);
  const selectedInfo = selected ? cellInfo(selected) : undefined;

  return (
    <aside className="card space-y-3 text-sm" aria-label={t('notebooks.collab.comments')}>
      <div className="flex items-center gap-2">
        <h2 className="text-base font-semibold">{t('notebooks.collab.comments')}</h2>
        <HelpTip id="workspace.collabComments" />
        <label className="ml-auto flex items-center gap-1 text-xs">
          <span className="sr-only">{t('notebooks.collab.filter')}</span>
          <select className="input !py-0.5 text-xs" value={filter} onChange={(e) => setFilter(e.target.value as Filter)}>
            <option value="open">{t('notebooks.collab.filterOpen')}</option>
            <option value="resolved">{t('notebooks.collab.filterResolved')}</option>
            <option value="all">{t('notebooks.collab.filterAll')}</option>
          </select>
        </label>
        <HelpTip id="workspace.collabResolve" />
      </div>

      {canWrite && (
        <div className="space-y-1.5">
          <p className="text-xs text-ink-500 dark:text-ink-400">
            {selectedInfo
              ? t('notebooks.collab.onCell', { n: selectedInfo.index + 1 })
              : t('notebooks.collab.pickCell')}
          </p>
          <div className="flex items-start gap-1">
            <textarea
              className="input min-h-[3.5rem] flex-1"
              value={draft}
              maxLength={5000}
              onChange={(e) => setDraft(e.target.value)}
              placeholder={t('notebooks.collab.placeholder')}
              aria-label={t('notebooks.collab.newComment')}
              disabled={!selectedInfo}
            />
            <HelpTip id="workspace.collabMention" />
          </div>
          <Button
            variant="primary"
            disabled={!selectedInfo || !draft.trim() || create.isPending}
            onClick={() =>
              selectedInfo &&
              create.mutate(
                { cell_id: selectedInfo.id, body: draft, quote: selectedInfo.firstLine },
                { onSuccess: () => setDraft('') },
              )
            }
          >
            {t('notebooks.collab.send')}
          </Button>
        </div>
      )}
      {error && (
        <p role="alert" className="text-danger-700 dark:text-danger-400">
          {error}
        </p>
      )}
      {list.isError && (
        <p role="alert" className="text-danger-700 dark:text-danger-400">
          {errorMessage(list.error)}
        </p>
      )}
      {list.data && threads.length === 0 && <p className="text-ink-500">{t('notebooks.collab.noComments')}</p>}

      <ul className="space-y-3">
        {threads.map(({ root, replies }) => {
          const info = cellInfo(root.cell_id);
          return (
            <li key={root.id} className="space-y-1.5 rounded border border-ink-200 p-2 dark:border-ink-700">
              <button
                type="button"
                className="block w-full truncate text-left text-xs font-medium text-accent-700 hover:underline dark:text-accent-300"
                onClick={() => onSelect(root.cell_id)}
              >
                {info ? t('notebooks.collab.cellLabel', { n: info.index + 1 }) : t('notebooks.collab.cellGone')}
                {root.quote ? ` · ${root.quote}` : ''}
              </button>
              {[root, ...replies].map((c) => (
                <CommentItem
                  key={c.id}
                  c={c}
                  isRoot={c.id === root.id}
                  onEdit={(body) => patch.mutate({ id: c.id, body })}
                  onDelete={() => remove.mutate(c.id)}
                />
              ))}
              <div className="flex flex-wrap items-center gap-2">
                {canWrite && (
                  <ReplyBox onSend={(body) => create.mutate({ cell_id: root.cell_id, body, parent_id: root.id })} />
                )}
                {(root.can_resolve || canWrite) && (
                  <Button
                    icon={root.resolved ? RotateCcw : Check}
                    onClick={() => patch.mutate({ id: root.id, resolved: !root.resolved })}
                  >
                    {root.resolved ? t('notebooks.collab.reopen') : t('notebooks.collab.resolve')}
                  </Button>
                )}
              </div>
            </li>
          );
        })}
      </ul>
    </aside>
  );
}

function CommentItem({
  c,
  isRoot,
  onEdit,
  onDelete,
}: {
  c: CollabComment;
  isRoot: boolean;
  onEdit: (body: string) => void;
  onDelete: () => void;
}) {
  const { t } = useTranslation('workspaces');
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(c.body);
  return (
    <div className={isRoot ? '' : 'ml-4 border-l-2 border-ink-200 pl-2 dark:border-ink-700'}>
      <p className="text-xs text-ink-500 dark:text-ink-400">
        <span className="font-medium text-ink-700 dark:text-ink-200">{who(c)}</span>
        {c.created_at ? ` · ${formatDateTime(c.created_at)}` : ''}
        {c.edited_at ? ` · ${t('notebooks.collab.edited')}` : ''}
        {c.resolved && isRoot ? ` · ${t('notebooks.collab.resolved')}` : ''}
      </p>
      {editing ? (
        <div className="space-y-1">
          <textarea
            className="input w-full"
            value={text}
            maxLength={5000}
            onChange={(e) => setText(e.target.value)}
            aria-label={t('notebooks.collab.edit')}
          />
          <div className="flex gap-2">
            <Button
              variant="primary"
              disabled={!text.trim()}
              onClick={() => {
                onEdit(text);
                setEditing(false);
              }}
            >
              {t('notebooks.collab.saveEdit')}
            </Button>
            <Button onClick={() => setEditing(false)}>{t('notebooks.collab.cancel')}</Button>
          </div>
        </div>
      ) : (
        <p className="whitespace-pre-wrap break-words">{c.body}</p>
      )}
      {!editing && (c.can_edit || c.can_delete) && (
        <div className="mt-0.5 flex gap-2 text-xs">
          {c.can_edit && (
            <button type="button" className="text-accent-700 hover:underline dark:text-accent-300" onClick={() => setEditing(true)}>
              {t('notebooks.collab.edit')}
            </button>
          )}
          {c.can_delete && (
            <button
              type="button"
              className="inline-flex items-center gap-0.5 text-danger-700 hover:underline dark:text-danger-400"
              onClick={onDelete}
            >
              <Trash2 className="h-3 w-3" aria-hidden />
              {t('notebooks.collab.delete')}
            </button>
          )}
        </div>
      )}
    </div>
  );
}

function ReplyBox({ onSend }: { onSend: (body: string) => void }) {
  const { t } = useTranslation('workspaces');
  const [open, setOpen] = useState(false);
  const [text, setText] = useState('');
  if (!open) return <Button onClick={() => setOpen(true)}>{t('notebooks.collab.reply')}</Button>;
  return (
    <div className="flex w-full items-start gap-1">
      <textarea
        className="input flex-1"
        value={text}
        maxLength={5000}
        onChange={(e) => setText(e.target.value)}
        aria-label={t('notebooks.collab.reply')}
      />
      <Button
        variant="primary"
        disabled={!text.trim()}
        onClick={() => {
          onSend(text);
          setText('');
          setOpen(false);
        }}
      >
        {t('notebooks.collab.send')}
      </Button>
    </div>
  );
}
