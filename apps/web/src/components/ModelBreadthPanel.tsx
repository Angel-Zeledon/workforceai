/** Workspace > Metrics: custom model metrics, neural networks, own estimators and vision base models. */

import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { modelBreadthApi } from '@/api/modelBreadth';
import { EstimatorsManager } from '@/components/breadth/EstimatorsManager';
import { MetricPreview } from '@/components/breadth/MetricPreview';
import { VisionFinetuneForm } from '@/components/VisionFinetuneForm';
import { Button } from '@/components/ui/Button';
import { ErrorBanner } from '@/components/ui/ErrorBanner';
import { useConfirmAction } from '@/components/useConfirmAction';

export function ModelBreadthPanel({ wsId }: { wsId: string }) {
  const { ask, dialog } = useConfirmAction();
  const { t } = useTranslation('settings');
  const qc = useQueryClient();
  const metrics = useQuery({ queryKey: ['model-metrics', wsId], queryFn: () => modelBreadthApi.metrics(wsId) });
  const neural = useQuery({ queryKey: ['neural', wsId], queryFn: () => modelBreadthApi.neural(wsId) });
  const vision = useQuery({ queryKey: ['vision-models', wsId], queryFn: () => modelBreadthApi.visionModels(wsId) });
  const [name, setName] = useState('');
  const [expression, setExpression] = useState('');
  const [better, setBetter] = useState<'high' | 'low'>('high');
  const create = useMutation({
    mutationFn: () =>
      modelBreadthApi.createMetric(wsId, {
        name,
        kind: 'expression',
        expression,
        greater_is_better: better === 'high',
      }),
    onSuccess: () => {
      setName('');
      setExpression('');
      void qc.invalidateQueries({ queryKey: ['model-metrics', wsId] });
    },
  });
  const archive = useMutation({
    mutationFn: (id: string) => modelBreadthApi.archiveMetric(id),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['model-metrics', wsId] }),
  });

  return (
    <>
      {dialog}
    <section className="space-y-8" aria-labelledby="breadth-title">
      <div>
        <h2 id="breadth-title" className="text-lg font-semibold">{t('breadth.title')}</h2>
        <p className="text-sm text-ink-600 dark:text-ink-400">{t('breadth.intro')}</p>
      </div>

      <div className="space-y-3">
        <h3 className="font-medium">{t('breadth.metrics.title')}</h3>
        <p className="text-sm text-ink-600 dark:text-ink-400">{t('breadth.metrics.help')}</p>
        {metrics.data?.length ? (
          <ul className="divide-y divide-ink-200 dark:divide-ink-800">
            {metrics.data.map((m) => (
              <li key={m.id} className="flex items-center justify-between gap-3 py-2 text-sm">
                <span>
                  <strong>{m.name}</strong>{' '}
                  <code className="text-xs">{m.kind === 'expression' ? m.expression : m.entrypoint}</code>
                  <span className="ml-2 text-ink-500">{m.greater_is_better ? t('breadth.metrics.higher') : t('breadth.metrics.lower')}</span>
                </span>
                <Button variant="ghost" onClick={() => ask({ kind: 'archive', name: m.name, onConfirm: () => archive.mutate(m.id) })}>{t('breadth.metrics.archive')}</Button>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-ink-500">{t('breadth.metrics.empty')}</p>
        )}
        <form
          className="grid gap-2 sm:grid-cols-[10rem_1fr_9rem_auto]"
          onSubmit={(e) => {
            e.preventDefault();
            create.mutate();
          }}
        >
          <input className="input" aria-label={t('breadth.metrics.name')} placeholder={t('breadth.metrics.name')} value={name} onChange={(e) => setName(e.target.value)} />
          <input className="input font-mono" aria-label={t('breadth.metrics.expression')} placeholder={t('breadth.metrics.expressionPlaceholder')} value={expression} onChange={(e) => setExpression(e.target.value)} />
          <select className="input" aria-label={t('breadth.metrics.direction')} value={better} onChange={(e) => setBetter(e.target.value as 'high' | 'low')}>
            <option value="high">{t('breadth.metrics.higher')}</option>
            <option value="low">{t('breadth.metrics.lower')}</option>
          </select>
          <Button type="submit" disabled={!name || !expression || create.isPending}>{t('breadth.metrics.add')}</Button>
        </form>
        {create.error ? <ErrorBanner error={create.error} /> : null}
        <MetricPreview wsId={wsId} expression={expression} />
      </div>

      <div className="space-y-2">
        <h3 className="font-medium">{t('breadth.neural.title')}</h3>
        {neural.data?.available ? (
          <p className="text-sm">{neural.data.gpu_image ? t('breadth.neural.readyGpu') : t('breadth.neural.ready')}</p>
        ) : (
          <p className="text-sm text-ink-500">{t('breadth.neural.absent')}</p>
        )}
      </div>

      <EstimatorsManager wsId={wsId} />

      <div className="space-y-2">
        <h3 className="font-medium">{t('breadth.vision.title')}</h3>
        <p className="text-sm text-ink-600 dark:text-ink-400">{t('breadth.vision.help')}</p>
        <ul className="divide-y divide-ink-200 text-sm dark:divide-ink-800">
          {(vision.data ?? []).map((m) => (
            <li key={m.slug} className="py-2">
              <strong>{m.name}</strong>{' '}
              <span className="text-ink-500">{t(`breadth.vision.task.${m.task}`)} · {m.license}</span>{' '}
              <span className={m.requires_ack ? 'pill-warn' : 'pill-success'}>
                {m.requires_ack ? t('breadth.vision.conditions') : t('breadth.vision.permissive')}
              </span>
            </li>
          ))}
        </ul>
      </div>
      <VisionFinetuneForm wsId={wsId} />
    </section>
    </>
  );
}
