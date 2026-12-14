/** Side panel with the comments of a dashboard and its panels; a note anchored on a mark is an annotation drawn under the chart. */
import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Pencil, Trash2, X } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { dashboardsDepthApi } from '@/api/dashboardsDepth';
import type { DashboardComment } from '@/api/dashboardTypes';
import { Markdown } from '@/components/Markdown';
import { dashboardCommentsKey, parseAnchor } from '@/components/dashboards/depth.helpers';
import { HelpTip } from '@/components/ui/HelpTip';
import { formatDateTime } from '@/i18n/format';

export interface CommentFocus {
  /** `panel:<id>` or `panel:<id>@<x>`; `null` writes on the dashboard itself. */
  anchor: string | null;
  /** Only show this panel's comments. */
  panel: string | null;
}

export function DashboardComments({
  dashboardId,
  comments,
  canWrite,
  focus,
  panelTitles,
  onFocus,
  onClose,
}: {
  dashboardId: string;
  comments: readonly DashboardComment[];
  canWrite: boolean;
  focus: CommentFocus;
  panelTitles: Record<string, string>;
  onFocus: (f: CommentFocus) => void;
  onClose: () => void;
}) {
  const { t } = useTranslation('dashboardsDepth');
  const qc = useQueryClient();
  const key = dashboardCommentsKey(dashboardId);
  const [text, setText] = useState('');
  const [editing, setEditing] = useState<{ id: string; body: string } | null>(null);
  const post = useMutation({
    mutationFn: () => dashboardsDepthApi.comments.create(dashboardId, text.trim(), focus.anchor ?? undefined),
    onSuccess: () => {
      setText('');
      void qc.invalidateQueries({ queryKey: key });
    },
  });
  const update = useMutation({
    mutationFn: (v: { id: string; body: string }) => dashboardsDepthApi.comments.update(v.id, v.body),
    onSuccess: () => {
      setEditing(null);
      void qc.invalidateQueries({ queryKey: key });
    },
  });
  const remove = useMutation({
    mutationFn: (id: string) => dashboardsDepthApi.comments.remove(id),
    onSuccess: () => void qc.invalidateQueries({ queryKey: key }),
  });

  const shown = focus.panel ? comments.filter((c) => parseAnchor(c.anchor)?.panel === focus.panel) : comments;
  const target = focus.anchor ? parseAnchor(focus.anchor) : null;
  const where = (a: string | null) => {
    const p = parseAnchor(a);
    if (!p) return t('comments.wholeDashboard');
    const title = panelTitles[p.panel] || p.panel;
    return p.x ? t('comments.onMark', { panel: title, x: p.x }) : t('comments.onPanel', { panel: title });
  };

  return (
    <aside aria-label={t('comments.title')} className="card space-y-3 self-start">
      <div className="flex items-center justify-between gap-2">
        <h2 className="flex items-center gap-1 text-sm font-medium">
          {t('comments.title')}
          <HelpTip id="bidash.comments" />
        </h2>
        <button type="button" className="btn-secondary" aria-label={t('comments.close')} onClick={onClose}>
          <X className="h-4 w-4" aria-hidden />
        </button>
      </div>
      {focus.panel ? (
        <p className="flex flex-wrap items-center gap-2 text-xs text-ink-500">
          {t('comments.filteredBy', { panel: panelTitles[focus.panel] || focus.panel })}
          <button type="button" className="underline" onClick={() => onFocus({ anchor: null, panel: null })}>
            {t('comments.showAll')}
          </button>
        </p>
      ) : null}
      {shown.length === 0 ? <p className="text-sm text-ink-500">{t('comments.empty')}</p> : null}
      <ol className="space-y-2">
        {shown.map((c) => (
          <li key={c.id} className="rounded-lg border border-ink-200 p-2 text-sm dark:border-ink-700">
            <p className="text-xs text-ink-500">
              <span className="font-medium text-ink-700 dark:text-ink-200">{c.author?.display_name || c.author?.email || t('comments.deletedUser')}</span>
              {' · '}
              <time dateTime={c.created_at}>{formatDateTime(c.created_at)}</time>
              {c.edited_at ? ` · ${t('comments.edited')}` : ''}
            </p>
            <p className="text-xs text-accent-700 dark:text-accent-400">{where(c.anchor)}</p>
            {editing?.id === c.id ? (
              <div className="mt-1 space-y-1">
                <textarea aria-label={t('comments.editAria')} className="input min-h-[64px] w-full" value={editing.body} maxLength={10000} onChange={(e) => setEditing({ id: c.id, body: e.target.value })} />
                <div className="flex justify-end gap-1">
                  <button type="button" className="btn-secondary" onClick={() => setEditing(null)}>
                    {t('comments.cancel')}
                  </button>
                  <button type="button" className="btn-primary" disabled={!editing.body.trim() || update.isPending} onClick={() => update.mutate({ id: c.id, body: editing.body.trim() })}>
                    {t('comments.save')}
                  </button>
                </div>
              </div>
            ) : (
              <Markdown source={c.body} className="mt-1" />
            )}
            {editing?.id !== c.id && (c.can_edit || c.can_delete) ? (
              <div className="mt-1 flex justify-end gap-1">
                {c.can_edit ? (
                  <button type="button" className="btn-secondary" aria-label={t('comments.editAria')} onClick={() => setEditing({ id: c.id, body: c.body })}>
                    <Pencil className="h-3.5 w-3.5" aria-hidden />
                  </button>
                ) : null}
                {c.can_delete ? (
                  <button type="button" className="btn-secondary" aria-label={t('comments.deleteAria')} disabled={remove.isPending} onClick={() => remove.mutate(c.id)}>
                    <Trash2 className="h-3.5 w-3.5" aria-hidden />
                  </button>
                ) : null}
              </div>
            ) : null}
          </li>
        ))}
      </ol>
      {remove.isError || update.isError ? (
        <p role="alert" className="text-xs text-danger-700 dark:text-danger-400">
          {errorMessage(remove.error ?? update.error)}
        </p>
      ) : null}

      {canWrite ? (
        <form
          className="space-y-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (text.trim() && !post.isPending) post.mutate();
          }}
        >
          <p className="flex flex-wrap items-center gap-2 text-xs text-ink-600 dark:text-ink-300">
            <span>{target ? (target.x ? t('comments.writingMark', { panel: panelTitles[target.panel] || target.panel, x: target.x }) : t('comments.writingPanel', { panel: panelTitles[target.panel] || target.panel })) : t('comments.writingDashboard')}</span>
            {focus.anchor ? (
              <button type="button" className="underline" onClick={() => onFocus({ ...focus, anchor: null })}>
                {t('comments.clearAnchor')}
              </button>
            ) : null}
          </p>
          <textarea aria-label={t('comments.writeAria')} className="input min-h-[72px] w-full" maxLength={10000} placeholder={t('comments.placeholder')} value={text} onChange={(e) => setText(e.target.value)} />
          {post.isError ? (
            <p role="alert" className="text-xs text-danger-700 dark:text-danger-400">
              {errorMessage(post.error)}
            </p>
          ) : null}
          <div className="flex justify-end">
            <button type="submit" className="btn-primary" disabled={!text.trim() || post.isPending}>
              {t('comments.post')}
            </button>
          </div>
        </form>
      ) : (
        <p className="text-xs text-ink-500">{t('comments.readOnly')}</p>
      )}
    </aside>
  );
}
