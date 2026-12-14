/**
 * The "Agents" tab of the Models section: AI agents with their approval inbox.
 *
 * Minimal first slice: list, create (form), run with a task, follow a run's steps,
 * approve or reject the calls that wait for a person. `?agent=<id>` opens an agent,
 * `&run=<id>` one of its runs. Roles are enforced by the API; the UI only hides
 * buttons a viewer cannot use.
 */

import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useSearchParams } from 'react-router-dom';
import { Bot, Plus } from 'lucide-react';
import { errorMessage, localizeCode } from '@/api/errors';
import {
  ACTIVE_RUN,
  agentApi,
  type Agent,
  type AgentApproval,
  type AgentRun,
  type AgentStep,
  type ToolRisk,
  type WriteMode,
} from '@/api/agentrt';
import { Dialog } from '@/components/Dialog';
import { EmptyState } from '@/components/ui/EmptyState';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { HelpLabel } from '@/components/workspace/HelpLabel';
import { formatRelativeTime } from '@/i18n/format';
import { EmptyNext } from '@/components/onboarding/EmptyNext';

const RISK_PILL: Record<ToolRisk, string> = {
  read: 'pill-neutral',
  write: 'pill-accent',
  destructive: 'pill bg-rose-50 text-rose-700 dark:bg-rose-500/15 dark:text-rose-300',
};

function json(value: unknown): string {
  try {
    return typeof value === 'string' ? value : JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
}

function useStatusText() {
  const { t } = useTranslation('genai');
  return (s: string) => t(`agents.status.${s}` as 'agents.status.ok', { defaultValue: s });
}

// ------------------------------------------------------------------ approvals

export function AgentApprovalsInbox({ wsId, canWrite }: { wsId: string; canWrite: boolean }) {
  const { t } = useTranslation('genai');
  const qc = useQueryClient();
  const [reason, setReason] = useState<Record<string, string>>({});
  const list = useQuery({
    queryKey: ['agent-approvals', wsId],
    queryFn: () => agentApi.approvals(wsId),
    enabled: !!wsId,
    refetchInterval: 5000,
  });
  const decide = useMutation({
    mutationFn: ({ id, approve }: { id: string; approve: boolean }) =>
      agentApi.decide(wsId, id, approve, reason[id]),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['agent-approvals', wsId] });
      qc.invalidateQueries({ queryKey: ['agent-runs', wsId] });
    },
  });
  const items: AgentApproval[] = list.data ?? [];
  return (
    <section className="card space-y-3 p-4" aria-labelledby="agent-inbox-title">
      <h3 id="agent-inbox-title" className="text-sm font-semibold">
        <WithHelp id="workspace.agentApproval">{t('agents.inbox.title')}</WithHelp>
      </h3>
      {list.isError && <p className="error">{errorMessage(list.error)}</p>}
      {items.length === 0 && !list.isLoading && <p className="hint">{t('agents.inbox.empty')}</p>}
      <ul className="space-y-3">
        {items.map((ap) => (
          <li key={ap.id} className="rounded-md border border-ink-200 p-3 dark:border-ink-700">
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <strong>{ap.agent_name ?? ap.agent_id}</strong>
              <code>{ap.tool}</code>
              <span className={RISK_PILL[ap.risk]}>{t(`agents.risk.${ap.risk}`)}</span>
              <HelpTip id="workspace.agentRisk" />
              <span className="hint ml-auto">{formatRelativeTime(ap.created_at)}</span>
            </div>
            {ap.summary && <p className="mt-1 text-sm">{ap.summary}</p>}
            <p className="mt-2 text-xs font-medium">{t('agents.inbox.arguments')}</p>
            <pre className="mt-1 max-h-40 overflow-auto rounded bg-ink-50 p-2 text-xs dark:bg-ink-900">
              {json(ap.arguments)}
            </pre>
            {canWrite && ap.can_decide ? (
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <input
                  className="input max-w-xs"
                  aria-label={t('agents.inbox.reason')}
                  placeholder={t('agents.inbox.reason')}
                  value={reason[ap.id] ?? ''}
                  onChange={(e) => setReason((r) => ({ ...r, [ap.id]: e.target.value }))}
                />
                <button
                  type="button"
                  className="btn-primary"
                  disabled={decide.isPending}
                  onClick={() => decide.mutate({ id: ap.id, approve: true })}
                >
                  {t('agents.inbox.approve')}
                </button>
                <button
                  type="button"
                  className="btn-secondary"
                  disabled={decide.isPending}
                  onClick={() => decide.mutate({ id: ap.id, approve: false })}
                >
                  {t('agents.inbox.reject')}
                </button>
              </div>
            ) : (
              <p className="hint mt-2">{t('agents.inbox.notYours')}</p>
            )}
          </li>
        ))}
      </ul>
      {decide.isError && <p className="error">{errorMessage(decide.error)}</p>}
    </section>
  );
}

// ------------------------------------------------------------------ new agent

function NewAgentDialog({ wsId, open, onClose }: { wsId: string; open: boolean; onClose: (a?: Agent) => void }) {
  const { t } = useTranslation('genai');
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [instructions, setInstructions] = useState('');
  const [tools, setTools] = useState<string[]>([]);
  const [writeMode, setWriteMode] = useState<WriteMode>('approve');
  const [maxSteps, setMaxSteps] = useState(8);
  const catalog = useQuery({ queryKey: ['agent-catalog', wsId], queryFn: () => agentApi.catalog(wsId), enabled: open });
  const create = useMutation({
    mutationFn: () =>
      agentApi.create(wsId, {
        name: name.trim(),
        description: description.trim() || undefined,
        spec: { instructions, tools, limits: { max_steps: maxSteps }, approval: { write: writeMode } },
      }),
    onSuccess: (a) => onClose(a),
  });
  const toggle = (n: string) => setTools((cur) => (cur.includes(n) ? cur.filter((x) => x !== n) : [...cur, n]));
  return (
    <Dialog
      open={open}
      onClose={() => onClose()}
      title={t('agents.new')}
      size="lg"
      footer={
        <button
          type="button"
          className="btn-primary"
          disabled={!name.trim() || !instructions.trim() || create.isPending}
          onClick={() => create.mutate()}
        >
          {create.isPending ? t('agents.creating') : t('agents.create')}
        </button>
      }
    >
      <div className="space-y-4">
        <div>
          <label className="field" htmlFor="agent-name">
            {t('agents.fields.name')}
          </label>
          <input id="agent-name" className="input" value={name} maxLength={80} onChange={(e) => setName(e.target.value)} />
        </div>
        <div>
          <label className="field" htmlFor="agent-description">
            {t('agents.fields.description')}
          </label>
          <input
            id="agent-description"
            className="input"
            value={description}
            onChange={(e) => setDescription(e.target.value)}
          />
        </div>
        <div>
          <HelpLabel htmlFor="agent-instructions" help="workspace.agentInstructions">
            {t('agents.fields.instructions')}
          </HelpLabel>
          <textarea
            id="agent-instructions"
            className="input min-h-[6rem]"
            value={instructions}
            maxLength={8000}
            onChange={(e) => setInstructions(e.target.value)}
          />
        </div>
        <fieldset>
          <legend className="field">
            <WithHelp id="workspace.agentTools">{t('agents.fields.tools')}</WithHelp>
          </legend>
          <ul className="space-y-1">
            {(catalog.data?.tools ?? []).map((tool) => (
              <li key={tool.name} className="flex items-start gap-2 text-sm">
                <input
                  id={`agent-tool-${tool.name}`}
                  type="checkbox"
                  checked={tools.includes(tool.name)}
                  onChange={() => toggle(tool.name)}
                />
                <label htmlFor={`agent-tool-${tool.name}`}>
                  <code>{tool.name}</code> <span className={RISK_PILL[tool.risk]}>{t(`agents.risk.${tool.risk}`)}</span>
                  <span className="hint block">{tool.description}</span>
                </label>
              </li>
            ))}
          </ul>
        </fieldset>
        <div>
          <HelpLabel htmlFor="agent-write-mode" help="workspace.agentWriteMode">
            {t('agents.fields.writeMode')}
          </HelpLabel>
          <select
            id="agent-write-mode"
            className="input"
            value={writeMode}
            onChange={(e) => setWriteMode(e.target.value as WriteMode)}
          >
            <option value="approve">{t('agents.writeModes.approve')}</option>
            <option value="auto">{t('agents.writeModes.auto')}</option>
          </select>
        </div>
        <div>
          <HelpLabel htmlFor="agent-max-steps" help="workspace.agentLimits">
            {t('agents.fields.maxSteps')}
          </HelpLabel>
          <input
            id="agent-max-steps"
            type="number"
            min={1}
            max={50}
            className="input max-w-[8rem]"
            value={maxSteps}
            onChange={(e) => setMaxSteps(Math.max(1, Math.min(50, Number(e.target.value) || 1)))}
          />
        </div>
        {create.isError && <p className="error">{errorMessage(create.error)}</p>}
      </div>
    </Dialog>
  );
}

// ------------------------------------------------------------------ run detail

function RunDetail({ wsId, runId, canWrite }: { wsId: string; runId: string; canWrite: boolean }) {
  const { t } = useTranslation('genai');
  const status = useStatusText();
  const qc = useQueryClient();
  const run = useQuery({
    queryKey: ['agent-run', wsId, runId],
    queryFn: () => agentApi.run(wsId, runId),
    refetchInterval: (q) => (q.state.data && !ACTIVE_RUN.includes(q.state.data.status) ? false : 1500),
  });
  const active = !run.data || ACTIVE_RUN.includes(run.data.status) || run.data.status === 'waiting_approval';
  const steps = useQuery({
    queryKey: ['agent-steps', wsId, runId],
    queryFn: () => agentApi.steps(wsId, runId),
    refetchInterval: active ? 1500 : false,
  });
  const cancel = useMutation({
    mutationFn: () => agentApi.cancel(wsId, runId),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['agent-run', wsId, runId] }),
  });
  const r: AgentRun | undefined = run.data;
  if (!r) return run.isError ? <p className="error">{errorMessage(run.error)}</p> : null;
  return (
    <section className="space-y-3" aria-label={t('agents.steps')}>
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="pill-neutral">{status(r.status)}</span>
        <span className="hint">{t('agents.version', { version: r.version })}</span>
        {canWrite && active && (
          <button type="button" className="btn-secondary ml-auto" onClick={() => cancel.mutate()}>
            {t('agents.cancel')}
          </button>
        )}
      </div>
      {r.error_code && (
        <p className="error">
          {t('agents.error')}: {localizeCode(r.error_code, r.error_params, r.error_code)}
        </p>
      )}
      {r.status === 'succeeded' && (
        <div>
          <p className="text-xs font-medium">{t('agents.output')}</p>
          <pre className="mt-1 max-h-60 overflow-auto rounded bg-ink-50 p-2 text-xs dark:bg-ink-900">
            {json(r.output?.answer)}
          </pre>
        </div>
      )}
      <h4 className="text-sm font-semibold">
        <WithHelp id="workspace.agentRunSteps">{t('agents.steps')}</WithHelp>
      </h4>
      {(steps.data ?? []).length === 0 && <p className="hint">{t('agents.noSteps')}</p>}
      <ol className="space-y-2">
        {(steps.data ?? []).map((s: AgentStep) => (
          <li key={s.id} className="rounded-md border border-ink-200 p-2 text-sm dark:border-ink-700">
            <div className="flex flex-wrap items-center gap-2">
              <span className="hint">#{s.seq}</span>
              <strong>{t(`agents.stepKind.${s.kind}`)}</strong>
              {s.tool && <code>{s.tool}</code>}
              {s.risk && <span className={RISK_PILL[s.risk]}>{t(`agents.risk.${s.risk}`)}</span>}
              <span className="pill-neutral">{status(s.status)}</span>
              {s.latency_ms != null && <span className="hint ml-auto">{Math.round(s.latency_ms)} ms</span>}
            </div>
            {s.error_code && <p className="hint mt-1">{localizeCode(s.error_code, null, s.error_code)}</p>}
            {(s.kind === 'tool' ? s.input : s.output) != null && (
              <pre className="mt-1 max-h-40 overflow-auto rounded bg-ink-50 p-2 text-xs dark:bg-ink-900">
                {json(s.kind === 'tool' ? s.input : s.output)}
              </pre>
            )}
            {s.kind === 'tool' && s.output != null && (
              <pre className="mt-1 max-h-40 overflow-auto rounded bg-ink-50 p-2 text-xs dark:bg-ink-900">
                {json(s.output)}
              </pre>
            )}
          </li>
        ))}
      </ol>
      {cancel.isError && <p className="error">{errorMessage(cancel.error)}</p>}
    </section>
  );
}

// ------------------------------------------------------------------ agent detail

function AgentDetail({
  wsId,
  agentId,
  runId,
  canWrite,
  onRun,
}: {
  wsId: string;
  agentId: string;
  runId: string | null;
  canWrite: boolean;
  onRun: (id: string | null) => void;
}) {
  const { t } = useTranslation('genai');
  const status = useStatusText();
  const qc = useQueryClient();
  const [input, setInput] = useState('');
  const agent = useQuery({ queryKey: ['agent', wsId, agentId], queryFn: () => agentApi.agent(wsId, agentId) });
  const runs = useQuery({
    queryKey: ['agent-runs', wsId, agentId],
    queryFn: () => agentApi.runs(wsId, agentId),
    refetchInterval: 4000,
  });
  const start = useMutation({
    mutationFn: () => agentApi.start(wsId, agentId, input.trim() || null),
    onSuccess: (run) => {
      setInput('');
      qc.invalidateQueries({ queryKey: ['agent-runs', wsId, agentId] });
      onRun(run.id);
    },
  });
  const a = agent.data;
  if (!a) return agent.isError ? <p className="error">{errorMessage(agent.error)}</p> : null;
  const lim = a.spec?.limits;
  return (
    <div className="grid gap-5 lg:grid-cols-2">
      <div className="space-y-4">
        <div>
          <h3 className="text-base font-semibold">{a.name}</h3>
          <p className="hint">
            <WithHelp id="workspace.agentVersion">{t('agents.version', { version: a.latest_version })}</WithHelp>
          </p>
          {a.description && <p className="mt-1 text-sm">{a.description}</p>}
        </div>
        <div className="text-sm">
          <p className="font-medium">
            <WithHelp id="workspace.agentTools">{t('agents.fields.tools')}</WithHelp>
          </p>
          <p>{(a.spec?.tools ?? []).join(', ') || '—'}</p>
          {lim && (
            <p className="hint mt-1">
              <WithHelp id="workspace.agentLimits">
                {t('agents.limitsSummary', { steps: lim.max_steps, calls: lim.max_tool_calls, seconds: lim.timeout_s })}
              </WithHelp>
            </p>
          )}
        </div>
        {canWrite && a.status === 'active' && (
          <div className="space-y-2">
            <label className="field" htmlFor="agent-run-input">
              {t('agents.fields.input')}
            </label>
            <textarea
              id="agent-run-input"
              className="input min-h-[4rem]"
              value={input}
              onChange={(e) => setInput(e.target.value)}
            />
            <button type="button" className="btn-primary" disabled={start.isPending} onClick={() => start.mutate()}>
              {start.isPending ? t('agents.starting') : t('agents.run')}
            </button>
            {start.isError && <p className="error">{errorMessage(start.error)}</p>}
          </div>
        )}
        <div>
          <h4 className="text-sm font-semibold">{t('agents.runs')}</h4>
          {(runs.data ?? []).length === 0 && <p className="hint">{t('agents.noRuns')}</p>}
          <ul className="mt-1 space-y-1">
            {(runs.data ?? []).map((r) => (
              <li key={r.id}>
                <button
                  type="button"
                  className={`w-full rounded px-2 py-1 text-left text-sm hover:bg-ink-50 dark:hover:bg-ink-800 ${
                    r.id === runId ? 'bg-ink-50 dark:bg-ink-800' : ''
                  }`}
                  onClick={() => onRun(r.id)}
                >
                  <span className="pill-neutral mr-2">{status(r.status)}</span>
                  <span className="hint">{formatRelativeTime(r.created_at)}</span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      </div>
      <div>{runId && <RunDetail key={runId} wsId={wsId} runId={runId} canWrite={canWrite} />}</div>
    </div>
  );
}

// ------------------------------------------------------------------ panel

export function AgentsPanel({ wsId, canWrite }: { wsId: string; canWrite: boolean }) {
  const { t } = useTranslation('genai');
  const qc = useQueryClient();
  const [params, setParams] = useSearchParams();
  const [creating, setCreating] = useState(false);
  const agentId = params.get('agent');
  const runId = params.get('run');
  const list = useQuery({ queryKey: ['agents', wsId], queryFn: () => agentApi.agents(wsId), enabled: !!wsId });

  const go = (agent: string | null, run: string | null = null) =>
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        if (agent) next.set('agent', agent);
        else next.delete('agent');
        if (run) next.set('run', run);
        else next.delete('run');
        return next;
      },
      { replace: true },
    );

  const agents = list.data ?? [];
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold">
            {t('agents.title')} <HelpTip id="workspace.agentRuntime" />
          </h2>
          <p className="hint max-w-3xl">{t('agents.intro')}</p>
        </div>
        {canWrite && !agentId && (
          <button type="button" className="btn-primary" onClick={() => setCreating(true)}>
            <Plus className="mr-1 inline h-4 w-4" aria-hidden />
            {t('agents.new')}
          </button>
        )}
      </div>

      <AgentApprovalsInbox wsId={wsId} canWrite={canWrite} />

      {agentId ? (
        <div className="space-y-3">
          <button type="button" className="btn-ghost" onClick={() => go(null)}>
            ← {t('agents.back')}
          </button>
          <AgentDetail wsId={wsId} agentId={agentId} runId={runId} canWrite={canWrite} onRun={(r) => go(agentId, r)} />
        </div>
      ) : (
        <>
          {list.isError && <p className="error">{t('agents.loadError')}</p>}
          {!list.isLoading && agents.length === 0 ? (
            <EmptyState icon={Bot} title={t('agents.empty')} description={t('agents.emptyHint')} extra={<EmptyNext wsId={wsId} />} />
          ) : (
            <ul className="divide-y divide-ink-100 rounded-md border border-ink-200 dark:divide-ink-800 dark:border-ink-700">
              {agents.map((a) => (
                <li key={a.id}>
                  <button
                    type="button"
                    className="flex w-full items-center gap-3 px-3 py-2 text-left hover:bg-ink-50 dark:hover:bg-ink-800"
                    onClick={() => go(a.id)}
                  >
                    <strong>{a.name}</strong>
                    <span className="hint">{t('agents.version', { version: a.latest_version })}</span>
                    <span className="hint ml-auto">{t('agents.runsCount', { count: a.runs_total })}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </>
      )}

      <NewAgentDialog
        wsId={wsId}
        open={creating}
        onClose={(a) => {
          setCreating(false);
          if (a) {
            qc.invalidateQueries({ queryKey: ['agents', wsId] });
            go(a.id);
          }
        }}
      />
    </div>
  );
}
