/** Saved batch jobs: name a way of scoring files you repeat, run it with a new file each time. */

import { useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Bookmark, Play, Trash2 } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { batchDefinitionsApi } from '@/api/endpoints';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { PredictionSinkHint } from '@/components/deploy/PredictionSinkCard';
import { WithHelp, HelpTip } from '@/components/ui/HelpTip';
import { formatDateTime } from '@/i18n/format';
import { useConfirmAction } from '@/components/useConfirmAction';

const INPUT =
  'w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100';

export function SavedBatchCard({
  deploymentId,
  active,
  canWrite,
}: {
  deploymentId: string;
  active: boolean;
  canWrite: boolean;
}) {
  const { ask, dialog } = useConfirmAction();
  const { t } = useTranslation('deploy');
  const qc = useQueryClient();
  const [name, setName] = useState('');
  const [notice, setNotice] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const [runId, setRunId] = useState<string | null>(null);
  const key = ['batch-definitions', deploymentId];
  const list = useQuery({
    queryKey: key,
    queryFn: () => batchDefinitionsApi.list(deploymentId),
    retry: false,
  });
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: key });
    void qc.invalidateQueries({ queryKey: ['batch-jobs', deploymentId] });
    void qc.invalidateQueries({ queryKey: ['batch'] });
  };
  const create = useMutation({
    mutationFn: () => batchDefinitionsApi.create(deploymentId, { name: name.trim() }),
    onSuccess: () => {
      setName('');
      refresh();
    },
  });
  const remove = useMutation({
    mutationFn: (id: string) => batchDefinitionsApi.remove(id),
    onSuccess: refresh,
  });
  const run = useMutation({
    mutationFn: (v: { id: string; file: File }) => batchDefinitionsApi.run(v.id, v.file),
    onSuccess: () => {
      setNotice(t('savedBatch.started'));
      refresh();
    },
  });
  const error = create.error ?? remove.error ?? run.error;
  return (
    <>
      {dialog}
    <Card
      header={
        <>
          <Bookmark className="h-4 w-4 text-ink-500" aria-hidden />
          <WithHelp id="deploy.savedBatch">{t('savedBatch.title')}</WithHelp>
        </>
      }
    >
      <div className="space-y-3">
        <p className="max-w-3xl text-[13px] text-ink-600 dark:text-ink-300">{t('savedBatch.intro')}</p>
        <PredictionSinkHint deploymentId={deploymentId} />
        <input
          ref={fileRef}
          type="file"
          accept=".csv,.xlsx,.parquet"
          className="sr-only"
          tabIndex={-1}
          aria-hidden
          data-testid="saved-batch-file"
          onChange={(e) => {
            const f = e.target.files?.[0];
            if (f && runId) run.mutate({ id: runId, file: f });
            e.target.value = '';
          }}
        />
        {list.isError ? (
          <p className="text-[13px] text-ink-500">{t('savedBatch.loadError')}</p>
        ) : (list.data ?? []).length === 0 ? (
          <p className="text-[13px] text-ink-500">{t('savedBatch.empty')}</p>
        ) : (
          <ul className="divide-y divide-[#f1f1f3] dark:divide-ink-800">
            {list.data!.map((s) => (
              <li key={s.id} className="flex flex-wrap items-center gap-2 py-2 text-[13px]">
                <span className="font-medium text-ink-900 dark:text-ink-50">{s.name}</span>
                <span className="text-[12px] text-ink-500">
                  {t('savedBatch.runs', { count: s.run_count })} ·{' '}
                  {s.last_run_at ? t('savedBatch.lastRun', { date: formatDateTime(s.last_run_at) }) : t('savedBatch.neverRun')}
                </span>
                {canWrite && (
                  <span className="ml-auto flex items-center gap-1.5">
                    <Button
                      disabled={!active || run.isPending}
                      onClick={() => {
                        setRunId(s.id);
                        setNotice(null);
                        // Wait one tick so the chosen definition is set before the picker answers.
                        window.setTimeout(() => fileRef.current?.click(), 0);
                      }}
                    >
                      <Play className="h-3.5 w-3.5" aria-hidden />
                      {t('savedBatch.run')}
                    </Button>
                    <button
                      type="button"
                      aria-label={t('savedBatch.delete')}
                      className="rounded p-1 text-ink-500 hover:bg-ink-100 dark:hover:bg-ink-800"
                      onClick={() => ask({ kind: 'delete', onConfirm: () => remove.mutate(s.id) })}
                    >
                      <Trash2 className="h-3.5 w-3.5" aria-hidden />
                    </button>
                  </span>
                )}
              </li>
            ))}
          </ul>
        )}
        {canWrite && (
          <div className="flex max-w-xl flex-wrap items-end gap-2">
            <div className="min-w-[12rem] flex-1 space-y-1">
              <div className="flex items-center gap-1">
                <label htmlFor="sb-name" className="text-[12px] font-medium text-ink-600 dark:text-ink-300">
                {t('savedBatch.name')}
              </label>
                <HelpTip id="deploy.savedBatch" />
              </div>
              <input
                id="sb-name"
                className={INPUT}
                maxLength={120}
                placeholder={t('savedBatch.namePlaceholder')}
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
            </div>
            <Button disabled={!name.trim() || create.isPending} onClick={() => create.mutate()}>
              {t('savedBatch.save')}
            </Button>
          </div>
        )}
        {notice && (
          <p role="status" className="text-[13px] text-success-700 dark:text-success-500">
            {notice}
          </p>
        )}
        {error && (
          <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
            {errorMessage(error)}
          </p>
        )}
      </div>
    </Card>
    </>
  );
}
