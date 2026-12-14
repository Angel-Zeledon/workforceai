/** Run history of the models, a "run" form with its options, and the backfill entry point. */
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Play, Rewind } from 'lucide-react';
import { transformsApi } from '@/api/transforms';
import type { RunInput, TransformRun } from '@/api/transforms';
import { Button } from '@/components/ui/Button';
import { EmptyState } from '@/components/ui/EmptyState';
import { HelpTip } from '@/components/ui/HelpTip';
import { Checkbox } from '@/components/ui/Checkbox';
import { formatDateTime, formatInteger } from '@/i18n/format';
import { BackfillDialog } from './BackfillDialog';
import { TestList } from './ModelsTab';
import { ErrorLine, codeText, inputCls, isActive, statusPill, useT } from './common';

export function RunsTab({ wsId, canWrite }: { wsId: string; canWrite: boolean }) {
  const tt = useT();
  const qc = useQueryClient();
  const [opts, setOpts] = useState({ upstream: false, downstream: false, full_refresh: false, tests: true });
  const [names, setNames] = useState('');
  const [open, setOpen] = useState<string | null>(null);
  const [backfill, setBackfill] = useState(false);
  const runs = useQuery({
    queryKey: ['transforms', wsId, 'runs'],
    queryFn: () => transformsApi.runs(wsId),
    refetchInterval: (q) => ((q.state.data ?? []).some((r) => isActive(r.status)) ? 2000 : false),
  });
  const start = useMutation({
    mutationFn: () => {
      const body: RunInput = { ...opts, models: names.split(',').map((s) => s.trim()).filter(Boolean) };
      return transformsApi.startRun(wsId, body);
    },
    onSuccess: (r) => {
      setOpen(r.id);
      void qc.invalidateQueries({ queryKey: ['transforms', wsId] });
    },
  });
  const items = runs.data ?? [];
  return (
    <div className="space-y-4">
      {canWrite ? (
        <div className="space-y-3 rounded-lg border border-ink-200 p-4 dark:border-ink-700">
          <div className="flex items-center gap-1.5">
            <h3 className="text-[14px] font-semibold">{tt('runs.runTitle')}</h3>
            <HelpTip id="transforms.run" />
          </div>
          <div className="space-y-1">
            <label htmlFor="tr-names" className="text-[12.5px] font-medium">{tt('runs.names')}</label>
            <input id="tr-names" className={inputCls} placeholder={tt('runs.namesPlaceholder')} value={names} onChange={(e) => setNames(e.target.value)} />
          </div>
          <div className="flex flex-wrap gap-x-5 gap-y-2 text-[13px]">
            {(['upstream', 'downstream', 'full_refresh', 'tests'] as const).map((k) => (
              <span key={k} className="inline-flex items-center gap-1.5">
                <Checkbox checked={opts[k]} onChange={(v) => setOpts((o) => ({ ...o, [k]: v }))} aria-label={tt(`runs.opt.${k}`)} />
                <span>{tt(`runs.opt.${k}`)}</span>
                <HelpTip id={`transforms.opt_${k}` as 'transforms.opt_upstream'} />
              </span>
            ))}
          </div>
          <ErrorLine error={start.error} />
          <div className="flex flex-wrap gap-2">
            <Button variant="primary" icon={Play} disabled={start.isPending} onClick={() => start.mutate()}>
              {tt('runs.start')}
            </Button>
            <Button icon={Rewind} onClick={() => setBackfill(true)}>
              {tt('runs.backfill')}
            </Button>
          </div>
        </div>
      ) : null}
      <ErrorLine error={runs.error} />
      {runs.isSuccess && items.length === 0 ? (
        <EmptyState icon={Play} title={tt('runs.emptyTitle')} description={tt('runs.emptyBody')} />
      ) : (
        <ul className="divide-y divide-ink-200 rounded-lg border border-ink-200 dark:divide-ink-700 dark:border-ink-700">
          {items.map((r) => (
            <li key={r.id}>
              <button type="button" className="flex w-full flex-wrap items-center gap-3 px-3 py-2.5 text-left hover:bg-ink-50 dark:hover:bg-ink-800/50" onClick={() => setOpen(open === r.id ? null : r.id)}>
                <span className={statusPill(r.status)}>{tt(`runStatus.${r.status}`)}</span>
                <span className="text-[13px]">{r.created_at ? formatDateTime(r.created_at) : ''}</span>
                <span className="text-[12px] text-ink-500">{tt(`runs.trigger.${r.trigger}`, { defaultValue: r.trigger })}</span>
                {r.partition_key ? <span className="pill-neutral">{r.partition_key}</span> : null}
                <span className="text-[12px] text-ink-600 dark:text-ink-300">
                  {r.summary ? tt('runs.summary', { ok: r.summary.succeeded + r.summary.unchanged, total: r.summary.models, rows: formatInteger(r.summary.rows_added) }) : ''}
                </span>
              </button>
              {open === r.id ? <RunDetail runId={r.id} canWrite={canWrite} /> : null}
            </li>
          ))}
        </ul>
      )}
      {backfill ? <BackfillDialog open wsId={wsId} onClose={() => setBackfill(false)} /> : null}
    </div>
  );
}

export function RunDetail({ runId, canWrite }: { runId: string; canWrite: boolean }) {
  const tt = useT();
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ['transforms', 'run', runId],
    queryFn: () => transformsApi.run(runId),
    refetchInterval: (s) => (isActive(s.state.data?.status) ? 2000 : false),
  });
  const cancel = useMutation({ mutationFn: () => transformsApi.cancelRun(runId), onSuccess: () => void qc.invalidateQueries({ queryKey: ['transforms'] }) });
  const r: TransformRun | undefined = q.data;
  if (!r) return <p className="px-3 py-2 text-[13px] text-ink-500">{tt('common.loading')}</p>;
  return (
    <div className="space-y-3 border-t border-ink-100 bg-ink-50/50 px-3 py-3 dark:border-ink-800 dark:bg-ink-800/30">
      {r.error_code ? <p className="text-[13px] text-red-600 dark:text-red-400">{codeText(r.error_code)}</p> : null}
      {canWrite && isActive(r.status) ? (
        <button type="button" className="text-[12.5px] text-accent-700 underline dark:text-accent-300" onClick={() => cancel.mutate()}>
          {tt('runs.cancel')}
        </button>
      ) : null}
      <div className="overflow-x-auto">
        <table className="w-full text-left text-[12.5px]">
          <thead className="text-ink-500">
            <tr>
              <th className="py-1 pr-3">{tt('models.col.name')}</th>
              <th className="py-1 pr-3">{tt('models.col.status')}</th>
              <th className="py-1 pr-3 text-right">{tt('runs.col.rowsIn')}</th>
              <th className="py-1 pr-3 text-right">{tt('runs.col.rowsAdded')}</th>
              <th className="py-1 pr-3 text-right">{tt('models.col.rows')}</th>
              <th className="py-1 pr-3">{tt('runs.col.version')}</th>
              <th className="py-1 pr-3">{tt('runs.col.engine')}</th>
              <th className="py-1 pr-3 text-right">{tt('runs.col.ms')}</th>
            </tr>
          </thead>
          <tbody>
            {(r.models ?? []).map((m) => (
              <tr key={m.id} className="border-t border-ink-100 align-top dark:border-ink-800">
                <td className="py-1 pr-3 font-medium">{m.model_name}</td>
                <td className="py-1 pr-3">
                  <span className={statusPill(m.status)}>{tt(`modelStatus.${m.status}`)}</span>
                  {m.error_code ? <span className="mt-1 block text-red-600 dark:text-red-400">{codeText(m.error_code, m.error_params)}</span> : null}
                  {m.error && m.error_code === 'transform_sql_failed' ? <code className="block max-w-md truncate text-[11px] text-ink-500">{m.error}</code> : null}
                  {m.tests && m.tests.length ? <TestList results={m.tests} /> : null}
                </td>
                <td className="py-1 pr-3 text-right tabular-nums">{m.rows_in == null ? '—' : formatInteger(m.rows_in)}</td>
                <td className="py-1 pr-3 text-right tabular-nums">{m.rows_added == null ? '—' : formatInteger(m.rows_added)}</td>
                <td className="py-1 pr-3 text-right tabular-nums">{m.rows_out == null ? '—' : formatInteger(m.rows_out)}</td>
                <td className="py-1 pr-3">{m.dataset_version ? `v${m.dataset_version}` : '—'}</td>
                <td className="py-1 pr-3">{m.engine ?? '—'}</td>
                <td className="py-1 pr-3 text-right tabular-nums">{m.duration_ms == null ? '—' : Math.round(m.duration_ms)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
