/**
 * One ranking of a run: classic models and LLM candidates scored on the same holdout rows.
 * Columns: the task metrics, measured latency per prediction and cost per 1,000 predictions,
 * so "good enough and cheap" is a reading, not a guess. LLM rows also say how many answers
 * were invalid or failed, and cannot be deployed as a model file.
 */
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { llmVsApi, type LlmVsComparison, type LlmVsRow } from '@/api/llmVs';
import { Button } from '@/components/ui/Button';
import { CodeBox } from '@/components/ui/CodeBox';
import { HelpTip } from '@/components/ui/HelpTip';
import { formatMs, formatPct, formatUsd } from './format';
import { callSnippet, useLlmVs } from './helpers';

export function LlmVsPanel({ runId, canEdit = true }: { runId: string; canEdit?: boolean }) {
  const { t } = useTranslation('studio');
  const qc = useQueryClient();
  const q = useLlmVs(runId);
  const cancel = useMutation({
    mutationFn: () => llmVsApi.cancel(runId),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['llm-vs', 'run', runId] }),
  });
  const data = q.data;
  if (!data || !data.has_candidates) return null;
  const running = data.status === 'running';
  return (
    <section aria-labelledby="llmvs-title">
      <div className="flex flex-wrap items-center gap-2">
        <h3
          id="llmvs-title"
          className="text-[15px] font-semibold text-ink-900 dark:text-ink-50"
        >
          {t('llmvs.title')}
        </h3>
        <HelpTip id="studio.llmCostPer1k" />
        {running && canEdit && (
          <Button className="sm:ml-auto" disabled={cancel.isPending} onClick={() => cancel.mutate()}>
            {t('llmvs.cancel')}
          </Button>
        )}
      </div>
      <p className="mt-1 text-[13px] text-ink-600 dark:text-ink-300">
        {t('llmvs.lead', { rows: data.max_rows ?? 0, column: data.text_column ?? '' })}
      </p>
      <p role="status" className="mt-1 text-[12.5px] text-ink-500 dark:text-ink-400">
        {data.classic_status === 'waiting' && t('llmvs.waitClassic')}
        {data.classic_status === 'scoring' && t('llmvs.scoringClassic')}
      </p>
      <RankingTable data={data} />
      <ul className="mt-3 space-y-1">
        {data.rows
          .filter((r) => r.kind === 'llm')
          .map((r) => (
            <LlmRowNotes key={r.id} row={r} template={data.template} />
          ))}
      </ul>
    </section>
  );
}

function RankingTable({ data }: { data: LlmVsComparison }) {
  const { t } = useTranslation('studio');
  const modeLabel = (r: LlmVsRow) =>
    r.mode === 'few_shot' ? t('llmvs.mode.few_shot', { k: r.k ?? 0 }) : t('llmvs.mode.zero_shot');
  return (
    <div className="mt-3 overflow-x-auto rounded-xl border border-[#ececef] dark:border-ink-800">
      <table className="w-full min-w-[640px] text-left text-[13px]">
        <caption className="sr-only">{t('llmvs.caption')}</caption>
        <thead className="bg-ink-50 text-[12px] text-ink-600 dark:bg-ink-900 dark:text-ink-300">
          <tr>
            <th scope="col" className="px-3 py-2">#</th>
            <th scope="col" className="px-3 py-2">{t('llmvs.col.model')}</th>
            <th scope="col" className="px-3 py-2 text-right">{t('llmvs.col.accuracy')}</th>
            <th scope="col" className="px-3 py-2 text-right">{t('llmvs.col.f1')}</th>
            <th scope="col" className="px-3 py-2 text-right">
              <span className="inline-flex items-center gap-1">
                {t('llmvs.col.latency')}
                <HelpTip id="studio.llmLatency" />
              </span>
            </th>
            <th scope="col" className="px-3 py-2 text-right">{t('llmvs.col.cost')}</th>
            <th scope="col" className="px-3 py-2 text-right">
              <span className="inline-flex items-center gap-1">
                {t('llmvs.col.invalid')}
                <HelpTip id="studio.llmInvalid" />
              </span>
            </th>
          </tr>
        </thead>
        <tbody>
          {data.rows.map((r) => (
            <tr key={`${r.kind}-${r.id}`} className="border-t border-[#f1f1f3] dark:border-ink-800">
              <td className="px-3 py-2 tabular-nums">{r.rank ?? '-'}</td>
              <td className="px-3 py-2">
                <span className="font-medium text-ink-900 dark:text-ink-50">{r.name}</span>
                <span className="ml-2 inline-block rounded-full bg-ink-100 px-2 py-0.5 text-[11px] text-ink-600 dark:bg-ink-800 dark:text-ink-300">
                  {r.kind === 'llm' ? t('llmvs.kind.llm') : t('llmvs.kind.classic')}
                </span>
                {r.kind === 'llm' && (
                  <span className="mt-0.5 block text-[12px] text-ink-500 dark:text-ink-400">
                    {modeLabel(r)}
                    {r.status === 'running' &&
                      ` - ${t('llmvs.progress', { done: r.rows_done ?? 0, total: r.rows_planned ?? 0 })}`}
                  </span>
                )}
                {r.baseline && (
                  <span className="ml-2 text-[12px] text-ink-500">{t('llmvs.baseline')}</span>
                )}
              </td>
              <td className="px-3 py-2 text-right tabular-nums">{formatPct(r.accuracy)}</td>
              <td className="px-3 py-2 text-right tabular-nums">{formatPct(r.f1_macro)}</td>
              <td className="px-3 py-2 text-right tabular-nums">{formatMs(r.latency_ms)}</td>
              <td className="px-3 py-2 text-right tabular-nums">
                {r.cost_kind === 'self_hosted'
                  ? t('llmvs.cost.self')
                  : r.cost_per_1k_usd == null
                    ? '-'
                    : t('llmvs.cost.usage', { cost: formatUsd(r.cost_per_1k_usd) })}
              </td>
              <td className="px-3 py-2 text-right tabular-nums">
                {r.kind === 'llm' && r.invalid != null ? r.invalid : '-'}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function LlmRowNotes({ row, template }: { row: LlmVsRow; template: LlmVsComparison['template'] }) {
  const { t } = useTranslation('studio');
  const mode =
    row.mode === 'few_shot' ? t('llmvs.mode.few_shot', { k: row.k ?? 0 }) : t('llmvs.mode.zero_shot');
  const [open, setOpen] = useState(false);
  const problems: string[] = [];
  if (row.invalid) problems.push(t('llmvs.invalidAnswers', { n: row.invalid }));
  if (row.failed) problems.push(t('llmvs.failedCalls', { n: row.failed }));
  if (row.timeouts) problems.push(t('llmvs.timeouts', { n: row.timeouts }));
  if (row.stopped_by_budget) problems.push(t('llmvs.stoppedBudget', { n: row.not_run ?? 0 }));
  if (row.status === 'failed') {
    problems.push(
      t(`llmvs.error.${row.error_code ?? 'unknown'}` as 'llmvs.error.unknown', {
        defaultValue: t('llmvs.error.unknown'),
      }),
    );
  }
  const snip = open
    ? callSnippet(window.location.origin, row.name, template.system, template.zero_shot_user, row.labels ?? [])
    : null;
  return (
    <li className="rounded-lg border border-ink-200 p-2.5 text-[12.5px] dark:border-ink-800">
      <p className="font-medium text-ink-800 dark:text-ink-100">
        {row.name} - {mode}
      </p>
      {problems.length > 0 && (
        <p className="mt-0.5 text-ink-600 dark:text-ink-300">{problems.join('. ')}.</p>
      )}
      <p className="mt-0.5 text-ink-500 dark:text-ink-400">{t('llmvs.deploy.body')}</p>
      <Button className="mt-1.5" aria-expanded={open} onClick={() => setOpen((v) => !v)}>
        {open ? t('llmvs.deploy.hide') : t('llmvs.deploy.show')}
      </Button>
      {snip && (
        <div className="mt-2 space-y-2">
          <CodeBox raw compact>{snip.curl}</CodeBox>
          <CodeBox raw compact>{snip.python}</CodeBox>
        </div>
      )}
    </li>
  );
}
