/** "Test with your own data": score a deployed model on a file of real outcomes. */

import { useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { FlaskConical, Trash2 } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { evaluationsApi } from '@/api/endpoints';
import type { HoldoutEvaluation } from '@/api/types';
import { StatusChip, type ChipTone } from '@/components/deploy/StatusChip';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { WithHelp, HelpTip } from '@/components/ui/HelpTip';
import { formatDateTime, formatInteger } from '@/i18n/format';
import { useConfirmAction } from '@/components/useConfirmAction';

const INPUT =
  'w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100';
const VERDICT_TONE: Record<string, ChipTone> = {
  better: 'success',
  similar: 'warn',
  worse: 'danger',
  unknown: 'neutral',
};
const PERCENT = new Set(['accuracy', 'balanced_accuracy', 'baseline_accuracy', 'mape']);

function show(key: string, v: number | null | undefined): string {
  if (v == null) return '-';
  return PERCENT.has(key) ? `${(v * 100).toFixed(1)}%` : String(Math.round(v * 1000) / 1000);
}

function Result({ ev }: { ev: HoldoutEvaluation }) {
  const { t } = useTranslation('deploy');
  const d = ev.details;
  return (
    <div className="space-y-2 rounded-lg border border-[#ececef] px-3 py-2.5 dark:border-ink-800" data-testid="holdout-result">
      <div className="flex flex-wrap items-center gap-2">
        <StatusChip tone={VERDICT_TONE[ev.verdict ?? 'unknown'] ?? 'neutral'}>
          {t(`holdout.verdict.${ev.verdict ?? 'unknown'}`)}
        </StatusChip>
        <span className="text-[12.5px] text-ink-500">
          {ev.filename ? `${ev.filename} · ` : ''}
          {t('holdout.rows', { count: ev.n_rows })} · {formatDateTime(ev.created_at)}
        </span>
      </div>
      <dl className="grid grid-cols-2 gap-2 sm:grid-cols-3">
        {Object.entries(ev.metrics)
          .filter(([, v]) => v != null)
          .map(([k, v]) => (
            <div key={k}>
              <dt className="text-[11.5px] text-ink-500">{t(`holdout.metric.${k}`, { defaultValue: k })}</dt>
              <dd className="font-mono text-[14px] tabular-nums text-ink-900 dark:text-ink-50">{show(k, v)}</dd>
            </div>
          ))}
      </dl>
      {d?.training_metrics && Object.keys(d.training_metrics).length > 0 && (
        <p className="text-[12px] text-ink-500">
          {t('holdout.trainingTitle')}:{' '}
          {Object.entries(d.training_metrics)
            .slice(0, 4)
            .map(([k, v]) => `${k} ${Math.round(v * 1000) / 1000}`)
            .join(' · ')}
        </p>
      )}
      {!!d?.duplicate_rows && (
        <p className="text-[12.5px] text-warn-700 dark:text-warn-500">{t('holdout.duplicates', { count: d.duplicate_rows })}</p>
      )}
      {!!d?.rows_without_outcome && (
        <p className="text-[12.5px] text-ink-500">{t('holdout.skipped', { count: d.rows_without_outcome })}</p>
      )}
    </div>
  );
}

export function HoldoutPanel({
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
  const fileRef = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [target, setTarget] = useState('');
  const [latest, setLatest] = useState<HoldoutEvaluation | null>(null);
  const history = useQuery({
    queryKey: ['evaluations', deploymentId],
    queryFn: () => evaluationsApi.list(deploymentId),
    retry: false,
  });
  const run = useMutation({
    mutationFn: () => evaluationsApi.create(deploymentId, file!, target.trim() || undefined),
    onSuccess: (ev) => {
      setLatest(ev);
      setFile(null);
      if (fileRef.current) fileRef.current.value = '';
      void qc.invalidateQueries({ queryKey: ['evaluations', deploymentId] });
    },
  });
  const remove = useMutation({
    mutationFn: (id: string) => evaluationsApi.remove(id),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['evaluations', deploymentId] }),
  });
  const past = (history.data ?? []).filter((e) => e.id !== latest?.id);
  return (
    <>
      {dialog}
    <Card
      header={
        <>
          <FlaskConical className="h-4 w-4 text-ink-500" aria-hidden />
          <WithHelp id="deploy.holdout">{t('holdout.title')}</WithHelp>
        </>
      }
    >
      <div className="space-y-3">
        <p className="max-w-3xl text-[13px] text-ink-600 dark:text-ink-300">{t('holdout.intro')}</p>
        {!active ? (
          <p className="text-[13px] text-ink-500">{t('holdout.noModel')}</p>
        ) : canWrite ? (
          <div className="grid max-w-2xl gap-3 sm:grid-cols-2">
            <div className="space-y-1">
              <div className="flex items-center gap-1">
                <label htmlFor="ho-file" className="text-[12px] font-medium text-ink-600 dark:text-ink-300">
                {t('holdout.file')}
              </label>
                <HelpTip id="deploy.holdout" />
              </div>
              <input
                id="ho-file"
                ref={fileRef}
                type="file"
                accept=".csv,.xlsx,.parquet"
                className="block w-full text-[13px]"
                onChange={(e) => setFile(e.target.files?.[0] ?? null)}
              />
            </div>
            <div className="space-y-1">
              <div className="flex items-center gap-1">
                <label htmlFor="ho-target" className="text-[12px] font-medium text-ink-600 dark:text-ink-300">
                {t('holdout.target')}
              </label>
                <HelpTip id="data.btTarget" />
              </div>
              <input
                id="ho-target"
                className={INPUT}
                value={target}
                maxLength={255}
                onChange={(e) => setTarget(e.target.value)}
              />
              <p className="text-[12px] text-ink-500">{t('holdout.targetHint')}</p>
            </div>
            <div className="sm:col-span-2">
              <Button variant="primary" disabled={!file || run.isPending} onClick={() => run.mutate()}>
                {run.isPending ? t('holdout.running') : t('holdout.run')}
              </Button>
            </div>
          </div>
        ) : null}
        {run.error && (
          <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
            {errorMessage(run.error)}
          </p>
        )}
        {latest && <Result ev={latest} />}
        <div className="space-y-1.5">
          <h3 className="text-[12.5px] font-semibold text-ink-700 dark:text-ink-200">{t('holdout.history')}</h3>
          {history.isError ? (
            <p className="text-[13px] text-ink-500">{t('holdout.loadError')}</p>
          ) : past.length === 0 && !latest ? (
            <p className="text-[13px] text-ink-500">{t('holdout.empty')}</p>
          ) : (
            <ul className="divide-y divide-[#f1f1f3] dark:divide-ink-800">
              {past.map((e) => (
                <li key={e.id} className="flex flex-wrap items-center gap-2 py-1.5 text-[13px]">
                  <StatusChip tone={VERDICT_TONE[e.verdict ?? 'unknown'] ?? 'neutral'}>
                    {t(`holdout.verdict.${e.verdict ?? 'unknown'}`)}
                  </StatusChip>
                  <span className="min-w-0 truncate text-ink-700 dark:text-ink-200">{e.filename ?? e.target}</span>
                  <span className="text-ink-500">
                    {formatInteger(e.n_rows)} · {formatDateTime(e.created_at)}
                  </span>
                  {canWrite && (
                    <button
                      type="button"
                      aria-label={t('holdout.delete')}
                      className="ml-auto rounded p-1 text-ink-500 hover:bg-ink-100 dark:hover:bg-ink-800"
                      onClick={() => ask({ kind: 'delete', onConfirm: () => remove.mutate(e.id) })}
                    >
                      <Trash2 className="h-3.5 w-3.5" aria-hidden />
                    </button>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </Card>
    </>
  );
}
