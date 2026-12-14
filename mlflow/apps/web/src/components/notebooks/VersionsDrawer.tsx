/** Notebook version history: list, compare two versions, restore one. */

import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { notebookMgmtApi } from '@/api/notebookServers';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { formatDateTime } from '@/i18n/format';

export function VersionsDrawer({
  notebookId,
  open,
  canEdit,
  onClose,
  onRestored,
  restoreFn,
}: {
  notebookId: string;
  open: boolean;
  canEdit: boolean;
  onClose: () => void;
  onRestored?: () => void;
  /** Replaces the plain restore (live co-editing restarts the shared document too). */
  restoreFn?: (version: number) => Promise<{ restored_from: number; version: number | null }>;
}) {
  const { t } = useTranslation('nbservers');
  const qc = useQueryClient();
  const [diffTo, setDiffTo] = useState<number | null>(null);

  const list = useQuery({
    queryKey: ['notebook-versions', notebookId],
    queryFn: () => notebookMgmtApi.versions(notebookId),
    enabled: open && !!notebookId,
  });
  const latest = list.data?.[0]?.version ?? null;
  const diff = useQuery({
    queryKey: ['notebook-diff', notebookId, diffTo, latest],
    queryFn: () => notebookMgmtApi.diff(notebookId, diffTo as number, latest as number),
    enabled: open && diffTo != null && latest != null,
  });
  const restore = useMutation({
    mutationFn: (v: number) => (restoreFn ? restoreFn(v) : notebookMgmtApi.restore(notebookId, v)),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['notebook-versions', notebookId] });
      onRestored?.();
    },
  });

  return (
    <Dialog open={open} onClose={onClose} title={t('versions.title')} size="lg">
      <div className="space-y-3">
        {list.isLoading && <p className="text-sm text-ink-500">{t('loading')}</p>}
        {list.isError && (
          <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
            {errorMessage(list.error)}
          </p>
        )}
        {list.data && list.data.length === 0 && (
          <p className="text-sm text-ink-500">{t('versions.empty')}</p>
        )}
        {list.data && list.data.length > 0 && (
          <ul className="divide-y divide-ink-200 dark:divide-ink-800">
            {list.data.map((v) => (
              <li key={v.version} className="flex flex-wrap items-center gap-2 py-2 text-sm">
                <span className="font-medium">{t('versions.version', { n: v.version })}</span>
                <span className="text-ink-500 dark:text-ink-400">
                  {v.created_at ? formatDateTime(v.created_at) : '-'} - {t(`versions.source.${v.source}`)}
                </span>
                {v.message && <span className="text-ink-500 dark:text-ink-400">{v.message}</span>}
                <span className="flex-1" />
                {v.version !== latest && (
                  <Button onClick={() => setDiffTo(v.version)}>
                    {t('versions.compare')}
                    <span className="sr-only"> {t('versions.version', { n: v.version })}</span>
                  </Button>
                )}
                {canEdit && v.version !== latest && (
                  <Button disabled={restore.isPending} onClick={() => restore.mutate(v.version)}>
                    {t('versions.restore')}
                    <span className="sr-only"> {t('versions.version', { n: v.version })}</span>
                  </Button>
                )}
              </li>
            ))}
          </ul>
        )}
        {restore.isError && (
          <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
            {errorMessage(restore.error)}
          </p>
        )}
        {restore.isSuccess && (
          <p role="status" className="text-sm text-success-700 dark:text-success-400">
            {t('versions.restored', { from: restore.data.restored_from, to: restore.data.version })}
          </p>
        )}
        {diffTo != null && diff.data && (
          <div className="space-y-2" aria-label={t('versions.diffTitle')}>
            <h3 className="text-sm font-semibold">
              {t('versions.diffHeading', { from: diff.data.from, to: diff.data.to })}
            </h3>
            {diff.data.changes.length === 0 && (
              <p className="text-sm text-ink-500">{t('versions.noChanges')}</p>
            )}
            {diff.data.changes.map((c) => (
              <div key={`${c.op}-${c.index}`} className="rounded border border-ink-200 p-2 text-xs dark:border-ink-800">
                <p className="font-medium">
                  {t(`versions.op.${c.op}`)} - {t('versions.cell', { n: c.index + 1 })} ({c.cell_type})
                </p>
                {c.diff && <pre className="mt-1 overflow-x-auto whitespace-pre-wrap font-mono">{c.diff}</pre>}
              </div>
            ))}
          </div>
        )}
        {diffTo != null && diff.isError && (
          <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
            {errorMessage(diff.error)}
          </p>
        )}
      </div>
    </Dialog>
  );
}
