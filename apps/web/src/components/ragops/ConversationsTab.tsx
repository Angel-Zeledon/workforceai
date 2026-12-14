/** Conversations found in traces: multi-turn judges, tool-call metrics and simulated users. */
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { Plus, Trash2 } from 'lucide-react';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { llmApi } from '@/api/llmEndpoints';
import { ragopsApi, runActive } from '@/api/ragops';
import type { RagSummary, SessionRow, SimResult, SimScenario } from '@/api/ragops';
import { formatDateTime, formatInteger } from '@/i18n/format';
import { ErrorLine, Field, RunBanner, fmtMetric, inputCls, useRun, useT } from './common';

const scoreOf = (v: number | { score: number | null } | undefined) => (typeof v === 'number' ? v : (v?.score ?? null));

function useEndpointOptions(wsId: string, tt: ReturnType<typeof useT>) {
  const eps = useQuery({ queryKey: ['llm-endpoints', wsId], queryFn: () => llmApi.endpoints(wsId) });
  return [{ value: '', label: tt('pipeline.none') }, ...(eps.data ?? []).filter((e) => e.enabled).map((e) => ({ value: e.name, label: e.name }))];
}

function JudgeDialog({ wsId, sessionIds, onClose, onStarted }: { wsId: string; sessionIds: string[]; onClose: () => void; onStarted: (runId: string) => void }) {
  const tt = useT();
  const opts = useEndpointOptions(wsId, tt);
  const rub = useQuery({ queryKey: ['ragops', wsId, 'rubrics'], queryFn: () => ragopsApi.rubrics(wsId) });
  const names = Object.keys(rub.data?.session ?? {});
  const [ep, setEp] = useState('');
  const [picked, setPicked] = useState<string[]>(['resolution', 'coherence']);
  const [budget, setBudget] = useState('1');
  const start = useMutation({
    mutationFn: () => ragopsApi.judgeSessions(wsId, { session_ids: sessionIds, endpoint: ep, rubrics: picked, budget_usd: Number(budget) || 1 }),
    onSuccess: (r) => onStarted(r.id),
  });
  return (
    <Dialog
      open
      onClose={onClose}
      title={tt('conv.judgeTitle', { count: sessionIds.length })}
      description={tt('conv.judgeBody')}
      footer={
        <>
          <Button onClick={onClose}>{tt('common.cancel')}</Button>
          <Button variant="primary" disabled={!ep || picked.length === 0 || start.isPending} onClick={() => start.mutate()}>
            {tt('conv.judgeRun')}
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <Field label={tt('conv.judgeEndpoint')} htmlFor="cj-ep" hint={tt('conv.judgeCost')}>
          <Select id="cj-ep" value={ep} onChange={setEp} options={opts} />
        </Field>
        <fieldset className="space-y-1.5">
          <legend className="flex items-center gap-1.5 text-[12.5px] font-medium">
            {tt('conv.rubrics')} <HelpTip id="ragops.sessionJudges" />
          </legend>
          <div className="flex flex-wrap gap-4">
            {names.map((n) => (
              <label key={n} className="flex items-center gap-1.5 text-[13px]">
                <input type="checkbox" checked={picked.includes(n)} onChange={(e) => setPicked((xs) => (e.target.checked ? [...xs, n] : xs.filter((x) => x !== n)))} />
                {tt(`conv.rubric.${n}`, { defaultValue: n })}
              </label>
            ))}
          </div>
        </fieldset>
        <Field label={tt('eval.budget')} htmlFor="cj-bud">
          <input id="cj-bud" type="number" min={0.01} step="0.1" className={inputCls} value={budget} onChange={(e) => setBudget(e.target.value)} />
        </Field>
        <p className="text-[12px] text-ink-500">{tt('eval.judgeAdvisory')}</p>
        <ErrorLine error={start.error} />
      </div>
    </Dialog>
  );
}

function SimDialog({ wsId, summary, onClose, onStarted }: { wsId: string; summary: RagSummary; onClose: () => void; onStarted: (runId: string) => void }) {
  const tt = useT();
  const opts = useEndpointOptions(wsId, tt);
  const pipes = useQuery({ queryKey: ['ragops', wsId, 'pipelines'], queryFn: () => ragopsApi.pipelines(wsId) });
  const [kind, setKind] = useState<'endpoint' | 'pipeline'>('endpoint');
  const [target, setTarget] = useState('');
  const [sim, setSim] = useState('');
  const [judge, setJudge] = useState('');
  const [turns, setTurns] = useState(4);
  const [budget, setBudget] = useState('1');
  const [scenarios, setScenarios] = useState<SimScenario[]>([{ goal: '' }]);
  const targets = kind === 'endpoint' ? opts : [{ value: '', label: tt('pipeline.none') }, ...(pipes.data ?? []).map((p) => ({ value: p.name, label: p.name }))];
  const patch = (i: number, p: Partial<SimScenario>) => setScenarios((xs) => xs.map((x, j) => (j === i ? { ...x, ...p } : x)));
  const valid = scenarios.filter((s) => s.goal.trim());
  const start = useMutation({
    mutationFn: () =>
      ragopsApi.simulate(wsId, {
        target: { kind, name: target },
        simulator_endpoint: sim,
        scenarios: valid.map((s) => ({ goal: s.goal.trim(), ...(s.persona?.trim() ? { persona: s.persona.trim() } : {}), ...(s.opening?.trim() ? { opening: s.opening.trim() } : {}) })),
        max_turns: turns,
        judge: judge ? { endpoint: judge } : null,
        emit_traces: true,
        budget_usd: Number(budget) || 1,
      }),
    onSuccess: (r) => onStarted(r.id),
  });
  return (
    <Dialog
      open
      onClose={onClose}
      size="lg"
      title={tt('sim.title')}
      description={tt('sim.body')}
      footer={
        <>
          <Button onClick={onClose}>{tt('common.cancel')}</Button>
          <Button variant="primary" disabled={!target || !sim || valid.length === 0 || start.isPending} onClick={() => start.mutate()}>
            {tt('sim.run')}
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label={tt('sim.targetKind')} htmlFor="sm-kind">
            <Select id="sm-kind" value={kind} onChange={(v) => { setKind(v as 'endpoint' | 'pipeline'); setTarget(''); }} options={[{ value: 'endpoint', label: tt('sim.kind.endpoint') }, { value: 'pipeline', label: tt('sim.kind.pipeline') }]} />
          </Field>
          <Field label={tt('sim.target')} htmlFor="sm-target">
            <Select id="sm-target" value={target} onChange={setTarget} options={targets} />
          </Field>
          <Field label={tt('sim.simulator')} htmlFor="sm-sim" hint={tt('sim.simulatorHint')}>
            <Select id="sm-sim" value={sim} onChange={setSim} options={opts} />
          </Field>
          <Field label={tt('sim.judge')} htmlFor="sm-judge" hint={tt('sim.judgeHint')}>
            <Select id="sm-judge" value={judge} onChange={setJudge} options={opts} />
          </Field>
          <Field label={tt('sim.turns')} htmlFor="sm-turns" hint={tt('sim.turnsHint', { max: summary.caps.sim_turns })}>
            <input id="sm-turns" type="number" min={1} max={summary.caps.sim_turns} className={inputCls} value={turns} onChange={(e) => setTurns(Math.max(1, Number(e.target.value) || 1))} />
          </Field>
          <Field label={tt('eval.budget')} htmlFor="sm-bud">
            <input id="sm-bud" type="number" min={0.01} step="0.1" className={inputCls} value={budget} onChange={(e) => setBudget(e.target.value)} />
          </Field>
        </div>
        <ol className="space-y-3">
          {scenarios.map((s, i) => (
            <li key={i} className="space-y-2 rounded-md border border-ink-200 p-3 dark:border-ink-700">
              <div className="flex items-end gap-2">
                <div className="flex-1">
                  <Field label={tt('sim.goal', { n: i + 1 })} htmlFor={`sm-g-${i}`}>
                    <input id={`sm-g-${i}`} className={inputCls} value={s.goal} onChange={(e) => patch(i, { goal: e.target.value })} />
                  </Field>
                </div>
                <Button variant="ghost" icon={Trash2} aria-label={tt('sim.removeScenario', { n: i + 1 })} disabled={scenarios.length === 1} onClick={() => setScenarios((xs) => xs.filter((_, j) => j !== i))} />
              </div>
              <div className="grid gap-2 sm:grid-cols-2">
                <Field label={tt('sim.persona')} htmlFor={`sm-p-${i}`}>
                  <input id={`sm-p-${i}`} className={inputCls} value={s.persona ?? ''} onChange={(e) => patch(i, { persona: e.target.value })} />
                </Field>
                <Field label={tt('sim.opening')} htmlFor={`sm-o-${i}`}>
                  <input id={`sm-o-${i}`} className={inputCls} value={s.opening ?? ''} onChange={(e) => patch(i, { opening: e.target.value })} />
                </Field>
              </div>
            </li>
          ))}
        </ol>
        {scenarios.length < summary.caps.sim_scenarios ? (
          <Button icon={Plus} onClick={() => setScenarios((xs) => [...xs, { goal: '' }])}>{tt('sim.addScenario')}</Button>
        ) : null}
        <p className="text-[12px] text-ink-500">{tt('sim.cost')}</p>
        <ErrorLine error={start.error} />
      </div>
    </Dialog>
  );
}

function SessionDetailPanel({ wsId, sessionId }: { wsId: string; sessionId: string }) {
  const tt = useT();
  const d = useQuery({ queryKey: ['ragops', wsId, 'session', sessionId], queryFn: () => ragopsApi.session(wsId, sessionId) });
  if (d.isLoading) return <p className="text-[13px] text-ink-500">{tt('common.loading')}</p>;
  if (!d.data) return <ErrorLine error={d.error} />;
  const x = d.data;
  return (
    <Card className="space-y-3 p-4">
      <h3 className="text-[13px] font-semibold">{tt('conv.detail', { id: sessionId })}</h3>
      {x.scores.length > 0 ? (
        <ul className="space-y-1 text-[12.5px]">
          {x.scores.map((s, i) => (
            <li key={i}>
              <span className="font-medium">{tt(`conv.rubric.${s.rubric}`, { defaultValue: s.rubric })}</span>: {fmtMetric(s.score)}
              {s.reason ? <span className="text-ink-500"> — {s.reason}</span> : null}
            </li>
          ))}
          <li className="text-[11.5px] text-ink-500">{tt('eval.judgeAdvisory')}</li>
        </ul>
      ) : null}
      <ol className="space-y-2">
        {x.turns.map((t) => (
          <li key={t.trace_id} className="space-y-1 rounded-md border border-ink-200 p-2.5 text-[12.5px] dark:border-ink-700">
            <p><span className="font-semibold">{tt('conv.user')}:</span> {t.user}</p>
            <p><span className="font-semibold">{tt('conv.assistant')}:</span> {t.assistant}</p>
            <p className="text-[11.5px] text-ink-500">
              {formatDateTime(t.started_at)} · {tt('conv.tokens', { count: formatInteger(t.tokens) })} ·{' '}
              <Link className="underline" to={`/workspaces/${wsId}/models?tab=traces&trace=${t.trace_id}`}>{tt('conv.openTrace')}</Link>
            </p>
          </li>
        ))}
      </ol>
      {x.tools.tools.length > 0 ? (
        <div>
          <h4 className="mb-1 text-[12px] font-semibold uppercase tracking-wide text-ink-500">{tt('conv.tools')}</h4>
          <ul className="text-[12.5px]">
            {x.tools.tools.map((t) => (
              <li key={t.name}>{t.name}: {tt('conv.toolLine', { calls: t.calls, errors: t.errors })}</li>
            ))}
          </ul>
        </div>
      ) : null}
    </Card>
  );
}

function SimResultView({ runId }: { runId: string }) {
  const tt = useT();
  const run = useRun<SimResult>(runId);
  const r = run.data;
  if (!r) return null;
  return (
    <Card className="space-y-3 p-4">
      <h3 className="text-[13px] font-semibold">{tt('sim.result')}</h3>
      <RunBanner run={r} />
      {r.result && !runActive(r) ? (
        <>
          <p className="text-[12.5px]">
            {tt('sim.summary', { scenarios: Number(r.result.metrics.scenarios ?? 0), turns: fmtMetric(r.result.metrics.avg_turns), goals: Number(r.result.metrics.goal_reached ?? 0) })}
          </p>
          <ul className="space-y-2">
            {r.result.items.map((it) => (
              <li key={it.session_id} className="rounded-md border border-ink-200 p-2.5 text-[12.5px] dark:border-ink-700">
                <p className="font-medium">{it.goal} <span className="font-normal text-ink-500">· {tt(`sim.ended.${it.ended}`, { defaultValue: it.ended })}</span></p>
                {Object.entries(it.scores).map(([k, v]) => (
                  <p key={k}>{tt(`conv.rubric.${k}`, { defaultValue: k })}: {fmtMetric(v.score)}</p>
                ))}
                <details>
                  <summary className="cursor-pointer text-ink-500">{tt('sim.transcript')}</summary>
                  <ul className="mt-1 space-y-0.5">
                    {it.turns.map((t, i) => (
                      <li key={i}><span className="font-semibold">{tt(`conv.${t.role}`)}:</span> {t.content}</li>
                    ))}
                  </ul>
                </details>
              </li>
            ))}
          </ul>
        </>
      ) : null}
    </Card>
  );
}

export function ConversationsTab({ wsId, summary }: { wsId: string; summary: RagSummary }) {
  const tt = useT();
  const qc = useQueryClient();
  const canWrite = summary.can_write;
  const [q, setQ] = useState('');
  const [sel, setSel] = useState<string[]>([]);
  const [open, setOpen] = useState<string | null>(null);
  const [judging, setJudging] = useState(false);
  const [simming, setSimming] = useState(false);
  const [runId, setRunId] = useState<string | null>(null);
  const [simRun, setSimRun] = useState<string | null>(null);
  const [days, setDays] = useState('7');

  const sessions = useQuery({ queryKey: ['ragops', wsId, 'sessions', q], queryFn: () => ragopsApi.sessions(wsId, { q: q.trim() || undefined, limit: 50 }) });
  const tools = useQuery({ queryKey: ['ragops', wsId, 'tools', days], queryFn: () => ragopsApi.toolMetrics(wsId, Number(days)) });
  const judgeRun = useRun(runId);
  const rows: SessionRow[] = sessions.data?.items ?? [];
  const rubricCols = Array.from(new Set(rows.flatMap((r) => Object.keys(r.scores))));

  return (
    <div className="space-y-4">
      <p className="text-[13px] text-ink-600 dark:text-ink-300">{tt('conv.intro')}</p>
      <div className="flex flex-wrap items-end gap-2">
        <div className="w-64">
          <Field label={tt('conv.search')} htmlFor="cv-q">
            <input id="cv-q" className={inputCls} value={q} onChange={(e) => setQ(e.target.value)} />
          </Field>
        </div>
        {canWrite ? (
          <>
            <Button disabled={sel.length === 0} onClick={() => setJudging(true)}>{tt('conv.judgeSelected', { count: sel.length })}</Button>
            <Button variant="primary" onClick={() => setSimming(true)}>{tt('sim.open')}</Button>
          </>
        ) : null}
      </div>
      <ErrorLine error={sessions.error} />
      {sessions.isSuccess && rows.length === 0 ? <p className="text-[13px]">{tt('conv.empty')}</p> : null}
      {rows.length > 0 ? (
        <div className="overflow-x-auto rounded-lg border border-ink-200 dark:border-ink-700">
          <table className="w-full text-left text-[12.5px]">
            <caption className="sr-only">{tt('conv.caption')}</caption>
            <thead>
              <tr className="border-b border-ink-200 text-ink-500 dark:border-ink-700">
                <th scope="col" className="w-8 px-2 py-1.5" />
                <th scope="col" className="px-2 py-1.5">{tt('conv.col.session')}</th>
                <th scope="col" className="px-2 py-1.5">{tt('conv.col.turns')}</th>
                <th scope="col" className="px-2 py-1.5">{tt('conv.col.last')}</th>
                <th scope="col" className="px-2 py-1.5">{tt('conv.col.errors')}</th>
                {rubricCols.map((c) => (
                  <th key={c} scope="col" className="px-2 py-1.5">{tt(`conv.rubric.${c}`, { defaultValue: c })}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.session_id} className="border-b border-ink-100 dark:border-ink-800">
                  <td className="px-2 py-1.5">
                    {canWrite ? (
                      <input type="checkbox" aria-label={tt('conv.select', { id: r.session_id })} checked={sel.includes(r.session_id)} onChange={(e) => setSel((xs) => (e.target.checked ? [...xs, r.session_id] : xs.filter((x) => x !== r.session_id)))} />
                    ) : null}
                  </td>
                  <td className="px-2 py-1.5">
                    <button type="button" className="font-medium text-accent-700 underline dark:text-accent-300" onClick={() => setOpen(r.session_id)}>{r.session_id}</button>
                  </td>
                  <td className="px-2 py-1.5 tabular-nums">{r.turns}</td>
                  <td className="px-2 py-1.5">{formatDateTime(r.last_at)}</td>
                  <td className="px-2 py-1.5 tabular-nums">{r.errors}</td>
                  {rubricCols.map((c) => (
                    <td key={c} className="px-2 py-1.5 tabular-nums">{fmtMetric(scoreOf(r.scores[c]))}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
      {judgeRun.data ? (
        <div className="space-y-2">
          <RunBanner run={judgeRun.data} />
          {!runActive(judgeRun.data) ? (
            <Button onClick={() => void qc.invalidateQueries({ queryKey: ['ragops', wsId, 'sessions'] })}>{tt('conv.refreshScores')}</Button>
          ) : null}
        </div>
      ) : null}
      {open ? <SessionDetailPanel wsId={wsId} sessionId={open} /> : null}
      {simRun ? <SimResultView runId={simRun} /> : null}

      <Card className="space-y-3 p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-1.5">
            <h3 className="text-[13px] font-semibold">{tt('tools.title')}</h3>
            <HelpTip id="ragops.toolMetrics" />
          </div>
          <div className="w-40">
            <Select aria-label={tt('tools.range')} value={days} onChange={setDays} options={['1', '7', '30'].map((d) => ({ value: d, label: tt('tools.days', { count: Number(d) }) }))} />
          </div>
        </div>
        <p className="text-[12px] text-ink-500">{tt('tools.note')}</p>
        {tools.data && tools.data.tools.length === 0 ? <p className="text-[13px]">{tt('tools.empty')}</p> : null}
        {tools.data && tools.data.tools.length > 0 ? (
          <table className="w-full text-left text-[12.5px]">
            <caption className="sr-only">{tt('tools.title')}</caption>
            <thead>
              <tr className="border-b border-ink-200 text-ink-500 dark:border-ink-700">
                <th scope="col" className="py-1 pr-3">{tt('tools.col.tool')}</th>
                <th scope="col" className="py-1 pr-3">{tt('tools.col.calls')}</th>
                <th scope="col" className="py-1 pr-3">{tt('tools.col.errorRate')}</th>
                <th scope="col" className="py-1 pr-3">{tt('tools.col.p50')}</th>
                <th scope="col" className="py-1">{tt('tools.col.p95')}</th>
              </tr>
            </thead>
            <tbody>
              {tools.data.tools.map((t) => (
                <tr key={t.name} className="border-b border-ink-100 dark:border-ink-800">
                  <th scope="row" className="py-1 pr-3 font-medium">{t.name}</th>
                  <td className="py-1 pr-3 tabular-nums">{formatInteger(t.calls)}</td>
                  <td className="py-1 pr-3 tabular-nums">{((t.error_rate ?? 0) * 100).toFixed(1)}%</td>
                  <td className="py-1 pr-3 tabular-nums">{t.p50_ms ?? '—'}</td>
                  <td className="py-1 tabular-nums">{t.p95_ms ?? '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : null}
      </Card>

      {judging ? <JudgeDialog wsId={wsId} sessionIds={sel} onClose={() => setJudging(false)} onStarted={(id) => { setRunId(id); setJudging(false); }} /> : null}
      {simming ? <SimDialog wsId={wsId} summary={summary} onClose={() => setSimming(false)} onStarted={(id) => { setSimRun(id); setSimming(false); }} /> : null}
    </div>
  );
}
