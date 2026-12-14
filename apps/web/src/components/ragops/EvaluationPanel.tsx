/** Retrieval evaluation of one pipeline: evaluation sets, runs (recall@k, MRR, judges) and their history. */
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Plus, Trash2 } from 'lucide-react';
import { Dialog } from '@/components/Dialog';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Select } from '@/components/ui/Select';
import { HelpTip } from '@/components/ui/HelpTip';
import { errorMessage } from '@/api/client';
import { llmApi } from '@/api/llmEndpoints';
import { ragopsApi, runActive } from '@/api/ragops';
import type { EvalItem, EvalResult, EvalSet, RagPipeline, RagRun, RagSummary } from '@/api/ragops';
import { formatDateTime } from '@/i18n/format';
import { ErrorLine, Field, RunBanner, fmtMetric, inputCls, useRun, useT } from './common';

const JUDGES = ['groundedness', 'relevance', 'correctness'] as const;

const blankItem = (): EvalItem => ({ question: '', expected: [{ document: '', contains: '' }] });

function EvalSetDialog({
  wsId,
  existing,
  onClose,
}: {
  wsId: string;
  existing: EvalSet | null;
  onClose: () => void;
}) {
  const tt = useT();
  const qc = useQueryClient();
  const [name, setName] = useState(existing?.name ?? '');
  const [items, setItems] = useState<EvalItem[]>(
    existing?.items.length
      ? existing.items.map((i) => ({ ...i, expected: i.expected.length ? i.expected : [{}] }))
      : [blankItem()],
  );
  const patch = (idx: number, p: Partial<EvalItem>) => setItems((xs) => xs.map((x, i) => (i === idx ? { ...x, ...p } : x)));
  const patchExp = (idx: number, p: { document?: string; contains?: string }) =>
    setItems((xs) => xs.map((x, i) => (i === idx ? { ...x, expected: [{ ...x.expected[0], ...p }] } : x)));
  const clean = (): EvalItem[] =>
    items
      .filter((i) => i.question.trim())
      .map((i) => {
        const e = i.expected[0] ?? {};
        const exp = { ...(e.document?.trim() ? { document: e.document.trim() } : {}), ...(e.contains?.trim() ? { contains: e.contains.trim() } : {}) };
        return {
          question: i.question.trim(),
          expected: Object.keys(exp).length ? [exp] : [],
          ...(i.reference_answer?.trim() ? { reference_answer: i.reference_answer.trim() } : {}),
        };
      });
  const save = useMutation({
    mutationFn: () =>
      existing
        ? ragopsApi.putEvalSet(existing.id, { name: name.trim(), items: clean() })
        : ragopsApi.createEvalSet(wsId, { name: name.trim(), items: clean() }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['ragops', wsId, 'eval-sets'] });
      onClose();
    },
  });
  return (
    <Dialog
      open
      onClose={onClose}
      size="xl"
      title={existing ? tt('eval.editSet') : tt('eval.newSet')}
      description={tt('eval.setBody')}
      footer={
        <>
          <Button onClick={onClose}>{tt('common.cancel')}</Button>
          <Button variant="primary" disabled={save.isPending || !name.trim() || clean().length === 0} onClick={() => save.mutate()}>
            {save.isPending ? tt('common.saving') : tt('common.save')}
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <Field label={tt('eval.setName')} htmlFor="es-name">
          <input id="es-name" className={inputCls} value={name} onChange={(e) => setName(e.target.value)} maxLength={80} />
        </Field>
        <ol className="space-y-3">
          {items.map((it, idx) => (
            <li key={idx} className="space-y-2 rounded-md border border-ink-200 p-3 dark:border-ink-700">
              <div className="flex items-start gap-2">
                <div className="flex-1">
                  <Field label={tt('eval.question', { n: idx + 1 })} htmlFor={`es-q-${idx}`}>
                    <input id={`es-q-${idx}`} className={inputCls} value={it.question} onChange={(e) => patch(idx, { question: e.target.value })} />
                  </Field>
                </div>
                <Button variant="ghost" icon={Trash2} aria-label={tt('eval.removeQuestion', { n: idx + 1 })} onClick={() => setItems((xs) => xs.filter((_, i) => i !== idx))} disabled={items.length === 1} />
              </div>
              <div className="grid gap-2 sm:grid-cols-3">
                <Field label={tt('eval.expectedDocument')} htmlFor={`es-d-${idx}`}>
                  <input id={`es-d-${idx}`} className={inputCls} value={it.expected[0]?.document ?? ''} onChange={(e) => patchExp(idx, { document: e.target.value })} />
                </Field>
                <Field label={tt('eval.expectedContains')} htmlFor={`es-c-${idx}`}>
                  <input id={`es-c-${idx}`} className={inputCls} value={it.expected[0]?.contains ?? ''} onChange={(e) => patchExp(idx, { contains: e.target.value })} />
                </Field>
                <Field label={tt('eval.reference')} htmlFor={`es-r-${idx}`}>
                  <input id={`es-r-${idx}`} className={inputCls} value={it.reference_answer ?? ''} onChange={(e) => patch(idx, { reference_answer: e.target.value })} />
                </Field>
              </div>
            </li>
          ))}
        </ol>
        <Button icon={Plus} onClick={() => setItems((xs) => [...xs, blankItem()])}>
          {tt('eval.addQuestion')}
        </Button>
        <ErrorLine error={save.error} />
      </div>
    </Dialog>
  );
}

function ResultView({ run }: { run: RagRun<EvalResult> }) {
  const tt = useT();
  const res = run.result;
  if (!res) return null;
  const m = res.metrics;
  const keys = Object.keys(m).filter((k) => k !== 'n');
  return (
    <div className="space-y-3">
      <p className="text-[12px] text-ink-500 dark:text-ink-400">{tt('eval.questionsScored', { count: Number(m.n ?? 0) })}</p>
      <div className="overflow-x-auto">
        <table className="w-full text-left text-[12.5px]">
          <caption className="sr-only">{tt('eval.metricsCaption')}</caption>
          <thead>
            <tr className="border-b border-ink-200 text-ink-500 dark:border-ink-700">
              <th scope="col" className="py-1 pr-4">{tt('eval.metric')}</th>
              <th scope="col" className="py-1">{tt('eval.value')}</th>
            </tr>
          </thead>
          <tbody>
            {keys.map((k) => (
              <tr key={k} className="border-b border-ink-100 dark:border-ink-800">
                <th scope="row" className="py-1 pr-4 font-medium">{k}</th>
                <td className="py-1 tabular-nums">{fmtMetric(m[k])}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {res.items.some((i) => i.judges) ? <p className="text-[12px] text-ink-500 dark:text-ink-400">{tt('eval.judgeAdvisory')}</p> : null}
      <details>
        <summary className="cursor-pointer text-[12.5px] font-medium">{tt('eval.perQuestion')}</summary>
        <ul className="mt-2 space-y-1.5 text-[12.5px]">
          {res.items.map((it, i) => (
            <li key={i} className="rounded border border-ink-200 px-2.5 py-1.5 dark:border-ink-700">
              <p className="font-medium">{it.question}</p>
              <p className="text-ink-500 dark:text-ink-400">
                {tt('eval.rr', { value: fmtMetric(it.rr as number | undefined) })}
                {it.judges
                  ? Object.entries(it.judges).map(([k, v]) => ` · ${k}: ${v.score == null ? '—' : v.score.toFixed(2)}`)
                  : ''}
                {it.judge_error ? ` · ${it.judge_error}` : ''}
              </p>
            </li>
          ))}
        </ul>
      </details>
    </div>
  );
}

export function EvaluationPanel({ wsId, pipeline, summary }: { wsId: string; pipeline: RagPipeline; summary: RagSummary }) {
  const tt = useT();
  const qc = useQueryClient();
  const canWrite = summary.can_write;
  const [setId, setSetId] = useState('');
  const [ks, setKs] = useState('1, 3, 5');
  const [judges, setJudges] = useState<string[]>([]);
  const [judgeEp, setJudgeEp] = useState('');
  const [budget, setBudget] = useState('1');
  const [editing, setEditing] = useState<EvalSet | 'new' | null>(null);
  const [toDelete, setToDelete] = useState<EvalSet | null>(null);
  const [runId, setRunId] = useState<string | null>(null);

  const sets = useQuery({ queryKey: ['ragops', wsId, 'eval-sets'], queryFn: () => ragopsApi.evalSets(wsId) });
  const endpoints = useQuery({ queryKey: ['llm-endpoints', wsId], queryFn: () => llmApi.endpoints(wsId) });
  const history = useQuery({ queryKey: ['ragops', wsId, 'pipeline-runs', pipeline.id], queryFn: () => ragopsApi.pipelineRuns(pipeline.id) });
  const run = useRun<EvalResult>(runId);

  const chosen = setId || sets.data?.[0]?.id || '';
  const parsedKs = ks.split(',').map((s) => Number(s.trim())).filter((n) => Number.isInteger(n) && n >= 1 && n <= 20);

  const start = useMutation({
    mutationFn: () =>
      ragopsApi.evaluate(pipeline.id, {
        eval_set_id: chosen,
        k_values: parsedKs.length ? parsedKs : [1, 3, 5],
        judges,
        judge_endpoint: judges.length ? judgeEp || null : null,
        ...(judges.length ? { budget_usd: Number(budget) || 1 } : {}),
      }),
    onSuccess: (r) => {
      qc.setQueryData(['ragops', 'run', r.id], r);
      setRunId(r.id);
      void qc.invalidateQueries({ queryKey: ['ragops', wsId, 'pipeline-runs', pipeline.id] });
    },
  });
  const cancel = useMutation({ mutationFn: (id: string) => ragopsApi.cancelRun(id), onSuccess: () => void run.refetch() });
  const delSet = useMutation({
    mutationFn: (id: string) => ragopsApi.deleteEvalSet(id),
    onSuccess: () => {
      setToDelete(null);
      void qc.invalidateQueries({ queryKey: ['ragops', wsId, 'eval-sets'] });
    },
  });
  const openSet = async (id: string) => setEditing(await ragopsApi.evalSet(id));

  const shown = run.data;
  const epOptions = [{ value: '', label: tt('pipeline.none') }, ...(endpoints.data ?? []).filter((e) => e.enabled).map((e) => ({ value: e.name, label: e.name }))];
  const notReady = pipeline.status !== 'ready';

  return (
    <div className="space-y-4">
      <Card className="space-y-3 p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-1.5">
            <h3 className="text-[13px] font-semibold">{tt('eval.setsTitle')}</h3>
            <HelpTip id="ragops.evalSet" />
          </div>
          {canWrite ? <Button icon={Plus} onClick={() => setEditing('new')}>{tt('eval.newSet')}</Button> : null}
        </div>
        {sets.data?.length === 0 ? <p className="text-[13px] text-ink-500">{tt('eval.noSets')}</p> : null}
        <ul className="divide-y divide-ink-200 dark:divide-ink-700">
          {sets.data?.map((s) => (
            <li key={s.id} className="flex items-center gap-2 py-1.5 text-[13px]">
              <span className="flex-1 font-medium">{s.name}</span>
              <span className="text-ink-500">{tt('eval.items', { count: s.count })}</span>
              <Button variant="ghost" onClick={() => void openSet(s.id)}>{canWrite ? tt('common.edit') : tt('common.view')}</Button>
              {canWrite ? <Button variant="ghost" icon={Trash2} aria-label={tt('eval.deleteSet', { name: s.name })} onClick={() => setToDelete(s as EvalSet)} /> : null}
            </li>
          ))}
        </ul>
      </Card>

      {canWrite ? (
        <Card className="space-y-3 p-4">
          <div className="flex items-center gap-1.5">
            <h3 className="text-[13px] font-semibold">{tt('eval.runTitle')}</h3>
            <HelpTip id="ragops.retrievalMetrics" />
          </div>
          {notReady ? <p className="text-[12.5px] text-amber-700 dark:text-amber-300">{tt('eval.notReady')}</p> : null}
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label={tt('eval.evalSet')} htmlFor="ev-set">
              <Select id="ev-set" value={chosen} onChange={setSetId} options={(sets.data ?? []).map((s) => ({ value: s.id, label: s.name }))} />
            </Field>
            <Field label={tt('eval.kValues')} htmlFor="ev-k" hint={tt('eval.kHint')}>
              <input id="ev-k" className={inputCls} value={ks} onChange={(e) => setKs(e.target.value)} />
            </Field>
          </div>
          <fieldset className="space-y-1.5">
            <legend className="flex items-center gap-1.5 text-[12.5px] font-medium">
              {tt('eval.judges')} <HelpTip id="ragops.judges" />
            </legend>
            <div className="flex flex-wrap gap-4">
              {JUDGES.map((j) => (
                <label key={j} className="flex items-center gap-1.5 text-[13px]">
                  <input type="checkbox" checked={judges.includes(j)} onChange={(e) => setJudges((xs) => (e.target.checked ? [...xs, j] : xs.filter((x) => x !== j)))} />
                  {tt(`eval.judge.${j}`)}
                </label>
              ))}
            </div>
          </fieldset>
          {judges.length ? (
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label={tt('eval.judgeEndpoint')} htmlFor="ev-jep" hint={tt('eval.judgeHint')}>
                <Select id="ev-jep" value={judgeEp} onChange={setJudgeEp} options={epOptions} />
              </Field>
              <Field label={tt('eval.budget')} htmlFor="ev-bud" hint={tt('eval.budgetHint', { max: summary.caps.judge_budget_usd })}>
                <input id="ev-bud" type="number" min={0.01} step="0.1" className={inputCls} value={budget} onChange={(e) => setBudget(e.target.value)} />
              </Field>
            </div>
          ) : null}
          <p className="text-[11.5px] text-ink-500 dark:text-ink-400">{tt('eval.capNote', { items: summary.caps.eval_items })}</p>
          <Button variant="primary" disabled={start.isPending || !chosen || notReady || (judges.length > 0 && !judgeEp)} onClick={() => start.mutate()}>
            {start.isPending ? tt('eval.running') : tt('eval.run')}
          </Button>
          <ErrorLine error={start.error} />
        </Card>
      ) : null}

      {shown ? (
        <Card className="space-y-3 p-4">
          <h3 className="text-[13px] font-semibold">{tt('eval.result')}</h3>
          <RunBanner run={shown} onCancel={canWrite ? () => cancel.mutate(shown.id) : undefined} />
          {!runActive(shown) ? <ResultView run={shown} /> : null}
        </Card>
      ) : null}

      <Card className="space-y-2 p-4">
        <h3 className="text-[13px] font-semibold">{tt('eval.history')}</h3>
        {history.data?.length === 0 ? <p className="text-[13px] text-ink-500">{tt('eval.noHistory')}</p> : null}
        <ul className="space-y-1 text-[12.5px]">
          {history.data?.map((r) => (
            <li key={r.id} className="flex flex-wrap items-center gap-2">
              <button type="button" className="font-medium text-accent-700 underline dark:text-accent-300" onClick={() => setRunId(r.id)}>
                {formatDateTime(r.created_at)}
              </button>
              <span>{tt(`run.status.${r.status}`)}</span>
              <span className="text-ink-500">
                {String((r.config as { eval_set?: string }).eval_set ?? '')}
                {r.result && (r.result as unknown as { metrics?: Record<string, number> }).metrics?.mrr != null
                  ? ` · MRR ${fmtMetric((r.result as unknown as { metrics: Record<string, number> }).metrics.mrr)}`
                  : ''}
              </span>
            </li>
          ))}
        </ul>
      </Card>

      {editing ? <EvalSetDialog wsId={wsId} existing={editing === 'new' ? null : editing} onClose={() => setEditing(null)} /> : null}
      <ConfirmDialog
        open={toDelete !== null}
        title={tt('eval.deleteTitle')}
        body={tt('eval.deleteBody', { name: toDelete?.name ?? '' })}
        confirmLabel={tt('common.delete')}
        pending={delSet.isPending}
        error={delSet.isError ? errorMessage(delSet.error) : undefined}
        onConfirm={() => toDelete && delSet.mutate(toDelete.id)}
        onClose={() => setToDelete(null)}
      />
    </div>
  );
}
