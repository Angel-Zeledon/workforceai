/** The saved explorations of a dataset: open, rename inline, delete; shows who owns each and when it changed. */
import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Pencil, Trash2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { pivotApi, type SavedPivot } from '@/api/pivot';
import { MaterializeButton } from '@/components/requests/MaterializeButton';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { formatDate } from '@/i18n/format';

const INPUT =
  'rounded-lg border border-ink-200 bg-white px-2.5 py-1 text-[13px] text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100';

export function SavedPivots({
  wsId,
  items,
  canWrite,
  onOpen,
  onRenamed,
  onRemove,
}: {
  wsId: string;
  items: SavedPivot[];
  canWrite: boolean;
  onOpen: (p: SavedPivot) => void;
  /** The server's row after a rename, so an open exploration keeps its name. */
  onRenamed?: (p: SavedPivot) => void;
  onRemove: (id: string) => void;
}) {
  const { t } = useTranslation('explore');
  const tx = t as unknown as (key: string, options?: Record<string, unknown>) => string;
  const qc = useQueryClient();
  const [editing, setEditing] = useState<string | null>(null);
  const [draft, setDraft] = useState('');
  const rename = useMutation({
    mutationFn: (v: { id: string; name: string }) => pivotApi.update(wsId, v.id, { name: v.name }),
    onSuccess: (p) => {
      setEditing(null);
      onRenamed?.(p);
      void qc.invalidateQueries({ queryKey: ['pivots', wsId] });
    },
  });
  const start = (p: SavedPivot) => {
    rename.reset();
    setEditing(p.id);
    setDraft(p.name);
  };
  return (
    <section className="card space-y-2" aria-label={t('saved.title')}>
      <h2 className="text-sm font-semibold">
        <WithHelp id="data.exploreSaved">{t('saved.title')}</WithHelp>
      </h2>
      <ul className="divide-y divide-ink-100 dark:divide-ink-800">
        {items.map((p) => (
          <li key={p.id} className="flex flex-wrap items-center justify-between gap-3 py-2">
            {editing === p.id ? (
              <form
                className="flex flex-wrap items-center gap-2"
                onSubmit={(e) => {
                  e.preventDefault();
                  if (draft.trim()) rename.mutate({ id: p.id, name: draft.trim() });
                }}
              >
                <input className={`${INPUT} w-56`} aria-label={t('saved.renameField', { name: p.name })} value={draft} maxLength={80} autoFocus onChange={(e) => setDraft(e.target.value)} />
                <button type="submit" className="btn-secondary" disabled={!draft.trim() || rename.isPending}>
                  {t('saved.renameSave')}
                </button>
                <button type="button" className="btn-ghost" onClick={() => setEditing(null)}>
                  {t('saved.renameCancel')}
                </button>
              </form>
            ) : (
              <div className="min-w-0">
                <button type="button" className="text-left text-[13px] font-medium text-accent-700 hover:underline dark:text-accent-300" onClick={() => onOpen(p)}>
                  {p.name}
                  <span className="ml-2 font-normal text-ink-500">{tx(`kinds.${p.kind}`)}</span>
                </button>
                <p className="text-[12px] text-ink-500 dark:text-ink-400">
                  {p.owner ? t('saved.owner', { name: p.owner.name }) : t('saved.noOwner')}
                  {p.updated_at ? ` · ${t('saved.updated', { date: formatDate(p.updated_at) })}` : ''}
                </p>
              </div>
            )}
            <div className="flex items-center gap-1">
              <MaterializeButton wsId={wsId} source={{ kind: 'pivot', id: p.id, name: p.name }} />
              {canWrite ? (
                <>
                  <button type="button" className="btn-ghost p-1.5" aria-label={t('saved.rename', { name: p.name })} onClick={() => start(p)}>
                    <Pencil className="h-4 w-4" aria-hidden />
                  </button>
                  <button type="button" className="btn-ghost p-1.5" aria-label={t('saved.delete', { name: p.name })} onClick={() => onRemove(p.id)}>
                    <Trash2 className="h-4 w-4" aria-hidden />
                  </button>
                </>
              ) : null}
            </div>
            {editing === p.id && rename.isError ? (
              <p role="alert" className="w-full text-sm text-danger-600 dark:text-danger-400">
                {errorMessage(rename.error)}
              </p>
            ) : null}
          </li>
        ))}
      </ul>
      {canWrite ? (
        <p className="flex items-center gap-1 text-[12px] text-ink-500 dark:text-ink-400">
          {t('saved.ownerNote')}
          <HelpTip id="bisem.exploreOwner" />
        </p>
      ) : null}
    </section>
  );
}
