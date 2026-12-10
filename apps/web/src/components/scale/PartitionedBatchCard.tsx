/** Batch scoring at scale: score a large dataset in partitions, with progress and Resume. */

import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { errorMessage, localizeCode } from '@/api/errors';
import { scaleApi, scaleKeys } from '@/api/scale';
import { api } from '@/api/client';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { WithHelp } from '@/components/ui/HelpTip';
import { formatInteger } from '@/i18n/format';

interface SourceRow {
  id: string;
  name: string;
  kind: string;
}

export function PartitionedBatchCard({
  deploymentId,
  workspaceId,
  active,
  canWrite,
}: {
  deploymentId: string;
  workspaceId: string;
  active: boolean;
  canWrite: boolean;
}) {
  const { t } = useTranslation('deploy');
  const qc = useQueryClient();
  const [sourceId, setSourceId] = useState('');
  const [batchId, setBatchId] = useState<string | null>(null);
  const sources = useQuery({
    queryKey: ['scale', 'batch-sources', workspaceId],
    queryFn: () => api.get<SourceRow[] | { items: SourceRow[] }>(`/workspaces/${workspaceId}/data-sources`).then((r) => (Array.isArray(r.data) ? r.data : r.data.items)),
    retry: false,
  });
  const start = useMutation({
    mutationFn: () => scaleApi.batch(deploymentId, { data_source_id: sourceId }),
    onSuccess: (b) => setBatchId(b.id),
  });
  const progress = useQuery({
    queryKey: scaleKeys.batch(batchId ?? ''),
    queryFn: () => scaleApi.partitions(batchId!),
    enabled: !!batchId,
    refetchInterval: (q) => (q.state.data && ['succeeded', 'failed'].includes(q.state.data.status) ? false : 2000),
  });
  const resume = useMutation({
    mutationFn: () => scaleApi.resume(batchId!),
    onSuccess: () => void qc.invalidateQueries({ queryKey: scaleKeys.batch(batchId ?? '') }),
  });
  if (!canWrite) return null;
  const p = progress.data?.progress;
  const failedPart = progress.data?.partitions.find((x) => x.error)?.error?.code;
  return (
    <Card header={<WithHelp id="deploy.scaleBatch">{t('scaleBatch.title')}</WithHelp>}>
      <div className="space-y-3 text-sm text-ink-700 dark:text-ink-200">
        <p>{t('scaleBatch.lead')}</p>
        <div className="flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-2">
            <span>{t('scaleBatch.source')}</span>
            <select
              className="rounded-lg border border-ink-200 bg-white px-2 py-1 dark:border-ink-700 dark:bg-ink-900"
              value={sourceId}
              onChange={(e) => setSourceId(e.target.value)}
            >
              <option value="">{t('scaleBatch.choose')}</option>
              {(sources.data ?? []).map((s) => (
                <option key={s.id} value={s.id} data-i18n-ignore>
                  {s.name}
                </option>
              ))}
            </select>
          </label>
          <Button variant="primary" disabled={!active || !sourceId || start.isPending} onClick={() => start.mutate()}>
            {t('scaleBatch.start')}
          </Button>
        </div>
        {start.error ? (
          <p role="alert" className="text-red-600 dark:text-red-400">
            {errorMessage(start.error)}
          </p>
        ) : null}
        {p ? (
          <div className="space-y-2">
            <div
              role="progressbar"
              aria-label={t('scaleBatch.progress')}
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={Math.round(p.pct)}
              className="h-2 w-full overflow-hidden rounded bg-ink-100 dark:bg-ink-800"
            >
              <div className="h-full bg-accent-500" style={{ width: `${p.pct}%` }} />
            </div>
            <p role="status">
              {t('scaleBatch.status', {
                done: formatInteger(p.succeeded),
                total: formatInteger(p.partitions),
                rows: formatInteger(p.rows_scored),
                failed: formatInteger(p.failed),
              })}
            </p>
            {failedPart ? <p role="alert">{localizeCode(failedPart, null, failedPart)}</p> : null}
            {p.failed > 0 || progress.data?.status === 'failed' ? (
              <Button disabled={resume.isPending} onClick={() => resume.mutate()}>
                {t('scaleBatch.resume')}
              </Button>
            ) : null}
          </div>
        ) : null}
      </div>
    </Card>
  );
}
