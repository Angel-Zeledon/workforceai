import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowLeft, Check, X } from 'lucide-react';
import { PlotlyFigure } from '@/components/PlotlyFigure';
import { HelpTip } from '@/components/ui/HelpTip';
import { errorMessage } from '@/api/client';
import { evalApi } from '@/api/llmEval';
import type { EvalCandidate, EvalResult } from '@/api/llmEval';
import { formatInteger } from '@/i18n/format';
import { ACTIVE, bestCandidate, pct, usd } from './format';

type Tt = (key: string, options?: Record<string, unknown>) => string;

function Verdict({ r }: { r: EvalResult | null }) {
  const { t } = useTranslation('llm');
  if (!r) return <span className="text-ink-400">-</span>;
  if (r.status === 'error') return <span className="text-danger-700 dark:text-danger-400">{t('eval.result.error')}</span>;
  if (r.status === 'not_run') return <span className="text-ink-400">{t('eval.result.notRun')}</span>;
  if (r.passed == null) return <span className="text-ink-500">{t('eval.result.unchecked')}</span>;
  return r.passed ? (
    <span className="inline-flex items-center gap-1 text-success-700 dark:text-success-400">
      <Check className="h-3.5 w-3.5" aria-hidden />
      {t('eval.result.pass')}
    </span>
  ) : (
    <span className="inline-flex items-center gap-1 text-danger-700 dark:text-danger-400">
      <X className="h-3.5 w-3.5" aria-hidden />
      {t('eval.result.fail')}
    </span>
  );
}

function Cell({ r }: { r: EvalResult | null }) {
  const { t } = useTranslation('llm');
  const tt = t as unknown as Tt;
  return (
    <div className="space-y-1">
      <Verdict r={r} />
      {r?.answer != null && (
        <p data-i18n-ignore className="max-h-24 overflow-y-auto whitespace-pre-wrap break-words text-xs">
          {r.answer}
        </p>
      )}
      {r?.error_code && <p className="text-xs text-danger-700 dark:text-danger-400" data-i18n-ignore>{r.error_code}</p>}
      {r?.judge_score != null && (
        <p className="text-xs text-ink-600 dark:text-ink-300">
          {t('eval.result.judge', { score: r.judge_score.toFixed(2) })}
          {r.judge_reason ? <span data-i18n-ignore>{`: ${r.judge_reason}`}</span> : null}
        </p>
      )}
      {r?.judge_error && <p className="text-xs text-warn-700 dark:text-warn-400">{tt(`eval.judgeError.${r.judge_error}`, { defaultValue: t('eval.judgeError.judge_failed') })}</p>}
      {r && r.status === 'ok' && (
        <p className="text-xs tabular-nums text-ink-500 dark:text-ink-400">
          {formatInteger(r.latency_ms)} ms, {usd(r.cost_usd)}
        </p>
      )}
    </div>
  );
}

function Summary({ cands }: { cands: EvalCandidate[] }) {
  const { t } = useTranslation('llm');
  const tt = t as unknown as Tt;
  const best = bestCandidate(cands);
  const labels = cands.map((c) => c.label);
  const figure = {
    data: [
      { type: 'bar', name: t('eval.chart.pass'), x: labels, y: cands.map((c) => (c.summary?.pass_rate ?? 0) * 100) },
      ...(cands.some((c) => c.summary?.judge)
        ? [{ type: 'bar', name: t('eval.chart.judge'), x: labels, y: cands.map((c) => (c.summary?.judge?.mean_score ?? 0) * 100) }]
        : []),
    ],
    layout: { barmode: 'group', title: { text: t('eval.chart.title') }, height: 260, yaxis: { range: [0, 100] } },
  };
  return (
    <div className="space-y-3">
      <div className="overflow-x-auto rounded-lg border border-ink-200 dark:border-ink-800">
        <table className="w-full text-left text-xs">
          <thead className="bg-ink-50 dark:bg-ink-900">
            <tr>
              <th scope="col" className="px-3 py-2 font-medium">{t('eval.col.candidate')}</th>
              <th scope="col" className="px-3 py-2 text-right font-medium">{t('eval.col.passRate')} <HelpTip id="workspace.llmPassRate" /></th>
              <th scope="col" className="px-3 py-2 text-right font-medium">{t('eval.col.judge')} <HelpTip id="workspace.llmJudge" /></th>
              <th scope="col" className="px-3 py-2 text-right font-medium">{t('eval.col.latency')}</th>
              <th scope="col" className="px-3 py-2 text-right font-medium">{t('eval.col.tokens')}</th>
              <th scope="col" className="px-3 py-2 text-right font-medium">{t('eval.col.cost')}</th>
              <th scope="col" className="px-3 py-2 font-medium">{t('eval.col.status')}</th>
            </tr>
          </thead>
          <tbody>
            {cands.map((c) => (
              <tr key={c.id} className="border-t border-ink-100 dark:border-ink-800">
                <td className="px-3 py-1.5">
                  <span className="font-medium" data-i18n-ignore>{c.label}</span>
                  {best?.id === c.id && <span className="ml-2 rounded bg-success-100 px-1.5 py-0.5 text-[10px] text-success-800 dark:bg-success-900/40 dark:text-success-300">{t('eval.best')}</span>}
                  <p className="font-mono text-ink-500 dark:text-ink-400" data-i18n-ignore>{c.endpoint} / {c.model}</p>
                  {c.system_prompt && <p className="max-w-xs truncate text-ink-500 dark:text-ink-400" title={c.system_prompt} data-i18n-ignore>{c.system_prompt}</p>}
                </td>
                <td className="px-3 py-1.5 text-right tabular-nums">{pct(c.summary?.pass_rate)}{c.summary ? ` (${c.summary.passed}/${c.summary.checked})` : ''}</td>
                <td className="px-3 py-1.5 text-right tabular-nums">{c.summary?.judge ? c.summary.judge.mean_score.toFixed(2) : '-'}</td>
                <td className="px-3 py-1.5 text-right tabular-nums">{c.summary?.latency_ms ? `${formatInteger(c.summary.latency_ms.p50)} / ${formatInteger(c.summary.latency_ms.p95)} ms` : '-'}</td>
                <td className="px-3 py-1.5 text-right tabular-nums">{c.summary ? `${formatInteger(c.summary.tokens_in)} / ${formatInteger(c.summary.tokens_out)}` : '-'}</td>
                <td className="px-3 py-1.5 text-right tabular-nums">{usd(c.summary?.cost_usd)}</td>
                <td className="px-3 py-1.5">
                  {tt(`eval.status.${c.status}`, { defaultValue: c.status })}
                  {c.error_code && <span className="block text-ink-500" data-i18n-ignore>{tt(`eval.runError.${c.error_code}`, { defaultValue: c.error_code })}</span>}
                  {c.summary && c.summary.errors > 0 && <span className="block text-danger-700 dark:text-danger-400">{t('eval.errorsCount', { count: c.summary.errors })}</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <PlotlyFigure figure={figure} ariaLabel={t('eval.chart.title')} hideToolbar height={260} />
    </div>
  );
}

export function RunView({ runId, onBack }: { runId: string; onBack: () => void }) {
  const { t } = useTranslation('llm');
  const tt = t as unknown as Tt;
  const qc = useQueryClient();
  const [diffOnly, setDiffOnly] = useState(false);
  const [offset, setOffset] = useState(0);
  const run = useQuery({
    queryKey: ['llm-eval-run', runId],
    queryFn: () => evalApi.run(runId),
    refetchInterval: (q) => (q.state.data && ACTIVE.includes(q.state.data.status) ? 2000 : false),
  });
  const done = !!run.data && !ACTIVE.includes(run.data.status);
  const compare = useQuery({
    queryKey: ['llm-eval-compare', runId, diffOnly, offset, run.data?.status],
    queryFn: () => evalApi.compare(runId, diffOnly, offset),
    enabled: done,
  });
  const cancel = useMutation({
    mutationFn: () => evalApi.cancelRun(runId),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['llm-eval-run', runId] }),
  });
  const r = run.data;
  const cmp = compare.data;
  return (
    <div className="space-y-4">
      <button type="button" className="btn-ghost text-sm" onClick={onBack}>
        <ArrowLeft className="mr-1 inline h-4 w-4" aria-hidden />
        {t('eval.back')}
      </button>
      {run.isError && <p role="alert" className="error">{errorMessage(run.error)}</p>}
      {r && (
        <>
          <header className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-base font-semibold" data-i18n-ignore>{r.set_name}</h3>
              <p className="text-xs text-ink-600 dark:text-ink-300">
                {tt(`eval.status.${r.status}`)} - {t('eval.spent', { spent: usd(r.spent_usd), cap: usd(r.budget_usd) })}
                {r.error_code ? ` - ${tt(`eval.runError.${r.error_code}`, { defaultValue: r.error_code })}` : ''}
              </p>
            </div>
            {ACTIVE.includes(r.status) && (
              <button type="button" className="btn-secondary" disabled={cancel.isPending} onClick={() => cancel.mutate()}>
                {t('eval.cancel')}
              </button>
            )}
          </header>
          {ACTIVE.includes(r.status) && (
            <p className="hint" aria-live="polite">
              {t('eval.progress', { done: r.candidates.reduce((n, c) => n + c.rows_done, 0), total: r.rows_planned * r.candidates.length })}
            </p>
          )}
          <Summary cands={r.candidates} />
          <p className="hint">{t('eval.judgeAdvisory')}</p>
        </>
      )}
      {done && (
        <section aria-labelledby="llm-eval-cmp" className="space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 id="llm-eval-cmp" className="text-sm font-semibold">{t('eval.compare.title')}</h3>
            <label className="flex items-center gap-2 text-xs">
              <input type="checkbox" checked={diffOnly} onChange={(e) => { setDiffOnly(e.target.checked); setOffset(0); }} />
              {t('eval.compare.onlyDiff')}
            </label>
          </div>
          {cmp && cmp.rows.length === 0 && <p className="hint">{t('eval.compare.empty')}</p>}
          <div className="overflow-x-auto">
            <div className="space-y-2">
              {(cmp?.rows ?? []).map((row) => (
                <div key={row.row_id} className="card-tight space-y-2">
                  <p className="text-xs"><span className="font-semibold">{t('eval.compare.input')}</span> <span data-i18n-ignore className="whitespace-pre-wrap break-words">{row.input}</span></p>
                  {row.expected && <p className="text-xs"><span className="font-semibold">{t('eval.compare.expected')}</span> <span data-i18n-ignore>{row.expected}</span></p>}
                  <div className="grid gap-3" style={{ gridTemplateColumns: `repeat(${cmp?.candidates.length ?? 1}, minmax(10rem, 1fr))` }}>
                    {(cmp?.candidates ?? []).map((c) => (
                      <div key={c.id}>
                        <p className="mb-1 text-xs font-medium text-ink-500 dark:text-ink-400" data-i18n-ignore>{c.label}</p>
                        <Cell r={row.results[c.id] ?? null} />
                      </div>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          </div>
          {cmp && cmp.total > 25 && (
            <div className="flex items-center gap-2 text-xs">
              <button type="button" className="btn-ghost" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 25))}>{t('eval.compare.prev')}</button>
              <span className="tabular-nums">{offset + 1}-{Math.min(offset + 25, cmp.total)} / {cmp.total}</span>
              <button type="button" className="btn-ghost" disabled={offset + 25 >= cmp.total} onClick={() => setOffset(offset + 25)}>{t('eval.compare.next')}</button>
            </div>
          )}
        </section>
      )}
    </div>
  );
}
