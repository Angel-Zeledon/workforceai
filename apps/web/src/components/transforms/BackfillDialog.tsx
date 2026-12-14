/** Backfill: run models (or a DAG pipeline) once per date partition, a few at a time, with retries. */
import { useState } from 'react';
import type { FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { transformsApi } from '@/api/transforms';
import type { Granularity } from '@/api/transforms';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { Select } from '@/components/ui/Select';
import { ErrorLine, Field, codeText, inputCls, statusPill, useT } from './common';

const GRANULARITIES: Granularity[] = ['day', 'hour', 'week', 'month'];

export function BackfillDialog({
  open,
  wsId,
  pipelineId,
  onClose,
}: {
  open: boolean;
  wsId: string;
  /** Present: backfill this DAG pipeline; absent: the models named below. */
  pipelineId?: string;
  onClose: () => void;
}) {
  const tt = useT();
  const qc = useQueryClient();
  const [start, setStart] = useState('');
  const [end, setEnd] = useState('');
  const [granularity, setGranularity] = useState<Granularity>('day');
  const [names, setNames] = useState('');
  const [concurrency, setConcurrency] = useState('2');
  const [retries, setRetries] = useState('1');
  const [id, setId] = useState<string | null>(null);

  const create = useMutation({
    mutationFn: () =>
      transformsApi.startBackfill(wsId, {
        start,
        end,
        granularity,
        concurrency: Number(concurrency) || 2,
        max_retries: Number(retries) || 0,
        ...(pipelineId ? { pipeline_id: pipelineId } : { selection: { models: names.split(',').map((s) => s.trim()).filter(Boolean) } }),
      }),
    onSuccess: (b) => setId(b.id),
  });
  const progress = useQuery({
    queryKey: ['transforms', 'backfill', id],
    queryFn: () => transformsApi.backfill(id as string),
    enabled: !!id,
    refetchInterval: (q) => (q.state.data?.status === 'running' ? 2000 : false),
  });
  const cancel = useMutation({
    mutationFn: () => transformsApi.cancelBackfill(id as string),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['transforms'] }),
  });
  const b = progress.data;
  const submit = (e: FormEvent) => {
    e.preventDefault();
    create.mutate();
  };

  return (
    <Dialog open={open} onClose={onClose} size="lg" title={tt('backfill.title')} description={tt('backfill.intro')}>
      {!id ? (
        <form className="space-y-3" onSubmit={submit}>
          <div className="grid gap-3 sm:grid-cols-3">
            <Field label={tt('backfill.start')} htmlFor="bf-start" help="transforms.backfillRange" hint={tt('backfill.dateHint')}>
              <input id="bf-start" className={inputCls} placeholder="2025-01-01" value={start} onChange={(e) => setStart(e.target.value)} />
            </Field>
            <Field label={tt('backfill.end')} htmlFor="bf-end">
              <input id="bf-end" className={inputCls} placeholder="2025-01-31" value={end} onChange={(e) => setEnd(e.target.value)} />
            </Field>
            <Field label={tt('backfill.granularity')} htmlFor="bf-gran" help="transforms.partition">
              <Select id="bf-gran" value={granularity} onChange={(v) => setGranularity(v as Granularity)} options={GRANULARITIES.map((g) => ({ value: g, label: tt(`backfill.gran.${g}`) }))} />
            </Field>
          </div>
          {!pipelineId ? (
            <Field label={tt('backfill.models')} htmlFor="bf-models" hint={tt('backfill.modelsHint')}>
              <input id="bf-models" className={inputCls} value={names} onChange={(e) => setNames(e.target.value)} />
            </Field>
          ) : (
            <p className="text-[12px] text-ink-500">{tt('backfill.pipelineHint')}</p>
          )}
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label={tt('backfill.concurrency')} htmlFor="bf-conc" help="transforms.concurrency">
              <input id="bf-conc" inputMode="numeric" className={inputCls} value={concurrency} onChange={(e) => setConcurrency(e.target.value)} />
            </Field>
            <Field label={tt('backfill.retries')} htmlFor="bf-retries" help="transforms.retries">
              <input id="bf-retries" inputMode="numeric" className={inputCls} value={retries} onChange={(e) => setRetries(e.target.value)} />
            </Field>
          </div>
          <ErrorLine error={create.error} />
          <div className="flex justify-end gap-2">
            <Button onClick={onClose}>{tt('common.cancel')}</Button>
            <Button type="submit" variant="primary" disabled={create.isPending || !start || !end || (!pipelineId && !names.trim())}>
              {tt('backfill.go')}
            </Button>
          </div>
        </form>
      ) : (
        <div className="space-y-3">
          {b ? (
            <>
              <div className="flex flex-wrap items-center gap-3 text-[13px]">
                <span className={statusPill(b.status)}>{tt(`runStatus.${b.status}`)}</span>
                <span>{tt('backfill.progress', { done: b.counts.succeeded ?? 0, total: b.total })}</span>
                {(b.counts.failed ?? 0) > 0 ? <span className="text-red-600">{tt('backfill.failed', { count: b.counts.failed })}</span> : null}
                {b.status === 'running' ? (
                  <button type="button" className="ml-auto text-accent-700 underline dark:text-accent-300" onClick={() => cancel.mutate()}>
                    {tt('backfill.stop')}
                  </button>
                ) : null}
              </div>
              <ul className="grid max-h-64 grid-cols-2 gap-1.5 overflow-auto text-[12px] sm:grid-cols-3">
                {b.partitions.map((p) => (
                  <li key={p.key} className="flex items-center justify-between gap-2 rounded border border-ink-200 px-2 py-1 dark:border-ink-700">
                    <span>{p.key}</span>
                    <span className={statusPill(p.status)} title={p.error_code ? (codeText(p.error_code) ?? '') : undefined}>
                      {tt(`backfill.part.${p.status}`)}
                      {p.attempts > 1 ? ` ×${p.attempts}` : ''}
                    </span>
                  </li>
                ))}
              </ul>
            </>
          ) : (
            <p className="text-[13px] text-ink-500">{tt('common.loading')}</p>
          )}
          <ErrorLine error={progress.error ?? cancel.error} />
          <div className="flex justify-end">
            <Button onClick={onClose}>{tt('common.close')}</Button>
          </div>
        </div>
      )}
    </Dialog>
  );
}
