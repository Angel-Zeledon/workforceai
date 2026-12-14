/** "Large data" card of a data source: size, partitions, memory estimate, prepare + sample preview. */

import { useState, type ReactNode } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Database } from 'lucide-react';
import { errorMessage, localizeCode } from '@/api/errors';
import { scaleApi, scaleKeys, type PushdownSpec, type ScaleDataset } from '@/api/scale';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { formatBytes, formatInteger } from '@/i18n/format';
import { PushdownBuilder } from './PushdownBuilder';
import { ScaleProfileCard } from './ScaleProfileCard';
import { strategyLabel } from './scale.helpers';
import { useConfirmAction } from '@/components/useConfirmAction';

const ACTIVE = new Set(['queued', 'running']);

export function LargeDataCard({
  dataSourceId,
  canWrite,
  target,
  task,
}: {
  dataSourceId: string;
  canWrite: boolean;
  target?: string | null;
  task?: string | null;
}) {
  const { ask, dialog } = useConfirmAction();
  const { t } = useTranslation('data');
  const qc = useQueryClient();
  const [onCap, setOnCap] = useState<'fail' | 'truncate'>('fail');
  const [spec, setSpec] = useState<Partial<PushdownSpec>>({});
  const [showPushdown, setShowPushdown] = useState(false);
  const key = scaleKeys.source(dataSourceId);
  const info = useQuery({
    queryKey: key,
    queryFn: () => scaleApi.source(dataSourceId),
    retry: false,
    // While a copy is being built, follow its progress.
    refetchInterval: (q) => (q.state.data?.copies.some((c) => ACTIVE.has(c.status)) ? 2000 : false),
  });
  const prepare = useMutation({
    mutationFn: () =>
      showPushdown ? scaleApi.materialize(dataSourceId, onCap, spec) : scaleApi.materialize(dataSourceId, onCap),
    onSuccess: () => void qc.invalidateQueries({ queryKey: key }),
  });
  const remove = useMutation({
    mutationFn: (id: string) => scaleApi.remove(id),
    onSuccess: () => void qc.invalidateQueries({ queryKey: key }),
  });
  const [preview, setPreview] = useState<Awaited<ReturnType<typeof scaleApi.samplePreview>> | null>(null);
  const sample = useMutation({
    mutationFn: (id: string) =>
      scaleApi.samplePreview(id, { ...(task ? { task } : {}), ...(target ? { target } : {}) }),
    onSuccess: setPreview,
  });

  const draw = useMutation({
    mutationFn: (id: string) =>
      scaleApi.trainingSample(id, { ...(task ? { task } : {}), ...(target ? { target } : {}) }),
  });
  const drawn = draw.data;
  const polling = useQuery({
    queryKey: ['scale', 'sample-draw', info.data?.active?.id ?? ''],
    queryFn: () => scaleApi.trainingSample(info.data!.active!.id, { ...(task ? { task } : {}), ...(target ? { target } : {}) }),
    enabled: !!drawn && !drawn.ready && !!info.data?.active,
    refetchInterval: (q) => (q.state.data?.ready ? false : 3000),
  });
  const sampleReady = drawn?.ready || polling.data?.ready;

  if (info.isPending || info.error || !info.data?.can_prepare) return null;
  const data = info.data;
  const active = data.active;
  const building = data.copies.find((c) => ACTIVE.has(c.status)) ?? null;
  const failed = !building && !active ? data.copies.find((c) => c.status === 'failed') ?? null : null;

  return (
    <>
      {dialog}
    <Card
      header={
        <>
          <Database className="h-4 w-4" aria-hidden />
          <WithHelp id="data.scaleOutOfCore">{t('scale.title')}</WithHelp>
        </>
      }
    >
      <div className="space-y-3 text-sm text-ink-700 dark:text-ink-200">
        <p>{t('scale.lead', { max: formatInteger(data.max_rows) })}</p>
        {active ? <Facts ds={active} /> : null}
        {building ? (
          <p role="status">
            {t('scale.building', {
              rows: formatInteger(building.progress?.rows ?? 0),
              partitions: formatInteger(building.progress?.partitions ?? 0),
            })}
          </p>
        ) : null}
        {failed?.error ? (
          <p role="alert" className="text-red-600 dark:text-red-400">
            {localizeCode(failed.error.code, failed.error.params, failed.error.message)}
          </p>
        ) : null}
        {prepare.error ? (
          <p role="alert" className="text-red-600 dark:text-red-400">
            {errorMessage(prepare.error)}
          </p>
        ) : null}
        {canWrite && !building && data.supports_pushdown ? (
          <div className="space-y-2">
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={showPushdown} onChange={(e) => setShowPushdown(e.target.checked)} />
              <span>{t('scale.pushdown.use')}</span>
            </label>
            {showPushdown ? <PushdownBuilder dataSourceId={dataSourceId} onSpec={setSpec} /> : null}
          </div>
        ) : null}
        {canWrite && !building ? (
          <div className="flex flex-wrap items-center gap-3">
            <div className="flex items-center gap-2">
              <label className="flex items-center gap-2">
              <span>{t('scale.onCap')}</span>
              <select
                className="rounded-lg border border-ink-200 bg-white px-2 py-1 dark:border-ink-700 dark:bg-ink-900"
                value={onCap}
                onChange={(e) => setOnCap(e.target.value as 'fail' | 'truncate')}
              >
                <option value="fail">{t('scale.onCapFail')}</option>
                <option value="truncate">{t('scale.onCapTruncate')}</option>
              </select>
              </label>
              {data.supports_pushdown ? <HelpTip id="data.scalePushdown" /> : null}
            </div>
            <Button variant="primary" disabled={prepare.isPending} onClick={() => prepare.mutate()}>
              {active ? t('scale.refresh') : t('scale.prepare')}
            </Button>
            {active ? (
              <Button disabled={remove.isPending} onClick={() => ask({ kind: 'remove', onConfirm: () => remove.mutate(active.id) })}>
                {t('scale.remove')}
              </Button>
            ) : null}
          </div>
        ) : null}
        {active ? (
          <div className="space-y-2">
            <Button disabled={sample.isPending} onClick={() => sample.mutate(active.id)}>
              {t('scale.previewSample')}
            </Button>
            <HelpTip id="data.scaleStratified" />
            <HelpTip id="data.scaleTimeSample" />
            {sample.error ? (
              <p role="alert" className="text-red-600 dark:text-red-400">
                {errorMessage(sample.error)}
              </p>
            ) : null}
            {canWrite ? (
              <div className="flex flex-wrap items-center gap-2">
                <Button disabled={draw.isPending} onClick={() => draw.mutate(active.id)}>
                  {t('scale.drawSample')}
                </Button>
                <HelpTip id="data.scaleDrawSample" />
                {sampleReady ? <span role="status">{t('scale.sampleReady')}</span> : null}
                {drawn && !drawn.ready && !sampleReady ? <span role="status">{t('scale.sampleDrawing')}</span> : null}
              </div>
            ) : null}
            {draw.error ? (
              <p role="alert" className="text-red-600 dark:text-red-400">
                {errorMessage(draw.error)}
              </p>
            ) : null}
            <ScaleProfileCard datasetId={active.id} />
            {preview ? (
              <p>
                {t('scale.sampleResult', {
                  sample: formatInteger(preview.sample_rows),
                  total: formatInteger(preview.total_rows),
                  strategy: strategyLabel(t, preview.strategy),
                })}
              </p>
            ) : null}
          </div>
        ) : null}
      </div>
    </Card>
    </>
  );
}

function Facts({ ds }: { ds: ScaleDataset }) {
  const { t } = useTranslation('data');
  const mem = ds.memory;
  return (
    <dl className="grid grid-cols-2 gap-x-6 gap-y-1 sm:grid-cols-4">
      <Fact k={t('scale.rows')} v={formatInteger(ds.rows)} />
      <Fact k={<WithHelp id="data.scalePartition">{t('scale.partitions')}</WithHelp>} v={formatInteger(ds.partitions)} />
      <Fact k={t('scale.size')} v={formatBytes(ds.size_bytes)} />
      <Fact
        k={<WithHelp id="data.scaleMemory">{t('scale.memory')}</WithHelp>}
        v={
          mem
            ? t('scale.memoryValue', {
                need: formatBytes(mem.estimated_memory_bytes),
                budget: formatBytes(mem.memory_budget_bytes),
              })
            : '-'
        }
      />
      {mem ? (
        <div className="col-span-2 sm:col-span-4" role="status">
          {mem.fits_in_memory ? t('scale.fits') : t('scale.outOfCore')}
          {ds.truncated ? ` ${t('scale.truncated')}` : ''}
        </div>
      ) : null}
    </dl>
  );
}

function Fact({ k, v }: { k: ReactNode; v: string }) {
  return (
    <div>
      <dt className="text-xs text-ink-500 dark:text-ink-400">{k}</dt>
      <dd className="font-medium">{v}</dd>
    </div>
  );
}
