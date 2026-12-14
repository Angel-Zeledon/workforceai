/**
 * The step timeline of one agent run: model decisions and tool calls, polled every second while
 * the run is live. Steps are fetched with `after_seq`; a step that can still change (planned,
 * waiting for approval, running) is fetched again until it settles.
 */
import { useEffect, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { agentApi, type AgentRun, type AgentStep } from '@/api/agentrt';
import { formatDateTime, formatInteger } from '@/i18n/format';
import { HelpTip } from '@/components/ui/HelpTip';
import { ErrorLine, Pre, RiskPill, StatusText } from './shipCommon';
import { LIVE_RUN, POLL_MS, codeText, mergeSteps, nextCursor, prettyJson, stepStatus, usd, useShipT } from './shipHelpers';

interface Decision {
  action?: string;
  tool?: string | null;
  arguments?: unknown;
  answer?: unknown;
  thought?: string | null;
  model?: string | null;
  problems?: unknown;
}

function StepItem({ step }: { step: AgentStep }) {
  const tt = useShipT();
  const latency = step.latency_ms != null ? `${Math.round(step.latency_ms)} ms` : null;
  if (step.kind === 'llm') {
    const d = (step.output && typeof step.output === 'object' ? step.output : {}) as Decision;
    return (
      <li className="rounded-md border border-ink-200 p-2.5 text-[13px] dark:border-ink-700">
        <div className="flex flex-wrap items-center gap-2">
          <span className="hint">#{step.seq}</span>
          <strong>{tt('trace.decision')}</strong>
          <StatusText status={stepStatus(step)} />
          {d.action === 'final' ? (
            <span className="pill-success">{tt('trace.finalAnswer')}</span>
          ) : d.tool ? (
            <span className="inline-flex items-center gap-1">
              {tt('trace.chooses')} <code>{d.tool}</code>
            </span>
          ) : null}
          <span className="hint ml-auto inline-flex items-center gap-1">
            {tt('trace.tokens', { input: formatInteger(step.tokens_in), output: formatInteger(step.tokens_out) })}
            <HelpTip id="workspace.agentShipTokens" />
            {latency ? ` · ${latency}` : ''}
          </span>
        </div>
        {d.thought ? (
          <p className="mt-1 text-ink-700 dark:text-ink-200">
            <span className="font-medium">{tt('trace.thought')}: </span>
            {d.thought}
          </p>
        ) : null}
        {d.action === 'final' && d.answer != null ? <Pre>{prettyJson(d.answer)}</Pre> : null}
        {d.action !== 'final' && d.arguments != null ? <Pre>{prettyJson(d.arguments)}</Pre> : null}
        {step.error_code ? <p className="mt-1 text-[12px] text-red-600 dark:text-red-400">{codeText(step.error_code)}</p> : null}
      </li>
    );
  }
  return (
    <li className="rounded-md border border-ink-200 p-2.5 text-[13px] dark:border-ink-700">
      <div className="flex flex-wrap items-center gap-2">
        <span className="hint">#{step.seq}</span>
        <strong>{tt('trace.toolCall')}</strong>
        {step.tool ? <code>{step.tool}</code> : null}
        {step.risk ? <RiskPill risk={step.risk} /> : null}
        <StatusText status={stepStatus(step)} />
        {latency ? <span className="hint ml-auto">{latency}</span> : null}
      </div>
      {step.error_code ? <p className="mt-1 text-[12px] text-ink-600 dark:text-ink-300">{codeText(step.error_code)}</p> : null}
      {step.input != null ? (
        <div className="mt-1">
          <p className="text-[11.5px] font-medium text-ink-500">{tt('trace.input')}</p>
          <Pre>{prettyJson(step.input)}</Pre>
        </div>
      ) : null}
      {step.output != null ? (
        <div className="mt-1">
          <p className="text-[11.5px] font-medium text-ink-500">{tt('trace.output')}</p>
          <Pre>{prettyJson(step.output)}</Pre>
        </div>
      ) : null}
    </li>
  );
}

export function RunSummary({ run }: { run: AgentRun }) {
  const tt = useShipT();
  return (
    <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-[12.5px] sm:grid-cols-4">
      <div>
        <dt className="hint">{tt('runs.col.version')}</dt>
        <dd>{tt('common.versionN', { version: run.version })}</dd>
      </div>
      <div>
        <dt className="hint">{tt('runs.col.steps')}</dt>
        <dd>{formatInteger(run.steps)}</dd>
      </div>
      <div>
        <dt className="hint">{tt('runs.col.tokens')}</dt>
        <dd>{formatInteger(run.tokens_in + run.tokens_out)}</dd>
      </div>
      <div>
        <dt className="hint">{tt('runs.col.cost')}</dt>
        <dd>{usd(run.cost_micro / 1e6)}</dd>
      </div>
    </dl>
  );
}

export function RunTrace({ wsId, runId, canWrite }: { wsId: string; runId: string; canWrite: boolean }) {
  const tt = useShipT();
  const qc = useQueryClient();
  const stepsRef = useRef<AgentStep[]>([]);
  const [showTrace, setShowTrace] = useState(false);
  const run = useQuery({
    queryKey: ['agent-run', wsId, runId],
    queryFn: () => agentApi.run(wsId, runId),
    refetchInterval: (q) => (q.state.data && !LIVE_RUN.includes(q.state.data.status) ? false : POLL_MS),
  });
  const live = !run.data || LIVE_RUN.includes(run.data.status);
  const steps = useQuery({
    queryKey: ['agent-steps-poll', wsId, runId],
    queryFn: async () => {
      const fresh = await agentApi.stepsAfter(wsId, runId, nextCursor(stepsRef.current));
      stepsRef.current = mergeSteps(stepsRef.current, fresh);
      return stepsRef.current;
    },
    refetchInterval: live ? POLL_MS : false,
  });
  const status = run.data?.status;
  const { refetch } = steps;
  useEffect(() => {
    // One last fetch when the run settles, so its closing steps show.
    if (status && !LIVE_RUN.includes(status)) void refetch();
  }, [status, refetch]);
  const trace = useQuery({
    queryKey: ['agent-trace', wsId, runId],
    queryFn: () => agentApi.trace(wsId, runId),
    enabled: showTrace,
  });
  const cancel = useMutation({
    mutationFn: () => agentApi.cancel(wsId, runId),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['agent-run', wsId, runId] }),
  });
  const r = run.data;
  if (!r) return run.isError ? <ErrorLine error={run.error} /> : <p className="hint">{tt('common.loading')}</p>;
  const answer = r.output && typeof r.output === 'object' ? r.output.answer : r.output;
  return (
    <section className="space-y-3" aria-label={tt('trace.title')}>
      <div className="flex flex-wrap items-center gap-2 text-[13px]">
        <StatusText status={r.status} />
        <span className="hint">{formatDateTime(r.created_at)}</span>
        {r.status === 'waiting_approval' ? <span className="hint">{tt('trace.waitingApproval')}</span> : null}
        {canWrite && live ? (
          <button type="button" className="btn-secondary ml-auto" disabled={cancel.isPending} onClick={() => cancel.mutate()}>
            {tt('trace.cancel')}
          </button>
        ) : null}
      </div>
      <RunSummary run={r} />
      {r.error_code ? (
        <p role="alert" className="text-[13px] text-red-600 dark:text-red-400">
          {tt('trace.stopped')}: {codeText(r.error_code, r.error_params)}
        </p>
      ) : null}
      {r.status === 'succeeded' ? (
        <div>
          <p className="flex items-center gap-1 text-[12.5px] font-medium">
            {tt('trace.finalAnswer')} <HelpTip id="workspace.agentShipFinalAnswer" />
          </p>
          <Pre>{prettyJson(answer)}</Pre>
        </div>
      ) : null}
      <h4 className="flex items-center gap-1 text-[13px] font-semibold">
        {tt('trace.steps')} <HelpTip id="workspace.agentRunSteps" />
      </h4>
      {(steps.data ?? []).length === 0 ? <p className="hint">{tt('trace.noSteps')}</p> : null}
      <ol className="space-y-2">
        {(steps.data ?? []).map((s) => (
          <StepItem key={s.seq} step={s} />
        ))}
      </ol>
      <ErrorLine error={steps.error ?? cancel.error} />
      <div className="flex items-center gap-1">
        <button type="button" className="btn-ghost text-[12.5px]" onClick={() => setShowTrace((v) => !v)}>
          {showTrace ? tt('trace.hideSpans') : tt('trace.showSpans')}
        </button>
        <HelpTip id="workspace.agentShipTrace" />
      </div>
      {showTrace && trace.data ? <Pre>{prettyJson(trace.data)}</Pre> : null}
      {showTrace ? <ErrorLine error={trace.error} /> : null}
    </section>
  );
}
