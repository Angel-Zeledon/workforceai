/** Bulk actions on selected traces: score with an LLM judge, add to an LLM test set; judge run progress. */

import { HelpLabel } from '@/components/ui/HelpLabel';
import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Gavel } from 'lucide-react';
import { Dialog } from '@/components/Dialog';
import { HelpTip } from '@/components/ui/HelpTip';
import { errorMessage } from '@/api/client';
import { localizeCode } from '@/api/errors';
import { genaiApi } from '@/api/genai';
import type { GenaiConfig, JudgeJob, ToEvalSet } from '@/api/genai';
import { evalApi } from '@/api/llmEval';
import { llmApi } from '@/api/llmEndpoints';
import { formatRelativeTime } from '@/i18n/format';
import { usd } from './helpers';

type TT = (key: string, options?: Record<string, unknown>) => string;

const ACTIVE = new Set(['queued', 'running']);
const STORED_JOB_ERRORS = new Set([
  'genai_judge_interrupted',
  'genai_judge_crashed',
  'genai_judge_budget_reached',
  'genai_judge_no_verdicts',
  'llm_budget_exceeded',
]);

const isActiveJob = (j: Pick<JudgeJob, 'status'>) => ACTIVE.has(j.status);

/** Sentence for a judge run's stored `error_code`. */
function useJobErrorText() {
  const { t } = useTranslation('genai');
  const tt = t as unknown as TT;
  return (code: string | null) =>
    code == null
      ? null
      : STORED_JOB_ERRORS.has(code)
        ? tt(`judge.errors.${code}`)
        : (localizeCode(code, null, code) ?? code);
}

export interface JudgeDialogProps {
  open: boolean;
  onClose: () => void;
  wsId: string;
  traceIds: string[];
  config: GenaiConfig;
  onStarted: (job: JudgeJob) => void;
}

export function JudgeDialog({ open, onClose, wsId, traceIds, config, onStarted }: JudgeDialogProps) {
  const { t } = useTranslation('genai');
  const qc = useQueryClient();
  const endpoints = useQuery({
    queryKey: ['llm-endpoints', wsId],
    queryFn: () => llmApi.endpoints(wsId),
    enabled: config.llm_endpoints_enabled,
  });
  const eps = (endpoints.data ?? []).filter((e) => e.enabled);
  const [endpoint, setEndpoint] = useState('');
  const [rubric, setRubric] = useState('');
  const [name, setName] = useState('');
  const [budget, setBudget] = useState(String(config.judge_default_budget_usd));
  const chosen = endpoint || eps[0]?.name || '';
  const budgetNum = Number(budget);
  const budgetOk = budget.trim() !== '' && Number.isFinite(budgetNum) && budgetNum > 0 && budgetNum <= config.judge_max_budget_usd;
  const tooMany = traceIds.length > config.judge_max_traces;
  const start = useMutation({
    mutationFn: () =>
      genaiApi.startJudge(wsId, {
        trace_ids: traceIds,
        endpoint: chosen,
        rubric: rubric.trim(),
        ...(name.trim() ? { name: name.trim() } : {}),
        budget_usd: budgetNum,
      }),
    onSuccess: (job) => {
      void qc.invalidateQueries({ queryKey: ['genai-judge-jobs', wsId] });
      onStarted(job);
      onClose();
    },
  });
  const ready = config.llm_endpoints_enabled && !!chosen && rubric.trim() !== '' && budgetOk && !tooMany && !start.isPending;

  return (
    <Dialog
      open={open}
      onClose={onClose}
      size="md"
      title={t('judge.title')}
      footer={
        <>
          <button type="button" className="btn-secondary" onClick={onClose}>
            {t('actions.cancel')}
          </button>
          <button type="button" className="btn-primary" disabled={!ready} onClick={() => start.mutate()}>
            <Gavel className="mr-1 inline h-4 w-4" aria-hidden />
            {t('judge.start')}
          </button>
        </>
      }
    >
      <div className="space-y-3">
        <p className="hint">
          {t('judge.intro')} <HelpTip id="workspace.genaiJudge" />
        </p>
        <p className="text-sm font-medium">{t('judge.count', { count: traceIds.length })}</p>
        {tooMany && (
          <p role="alert" className="error">
            {t('judge.tooMany', { max: config.judge_max_traces })}
          </p>
        )}
        {!config.llm_endpoints_enabled ? (
          <p className="error">{t('judge.unavailable')}</p>
        ) : endpoints.data && eps.length === 0 ? (
          <p className="error">{t('judge.noEndpoints')}</p>
        ) : (
          <HelpLabel help="workspace.llmEndpoint" label={t('judge.endpoint')} className="block text-xs">
            <select className="input mt-1 w-full" value={chosen} onChange={(e) => setEndpoint(e.target.value)}>
              {eps.map((e) => (
                <option key={e.id} value={e.name} data-i18n-ignore>
                  {e.name} ({e.primary_model})
                </option>
              ))}
            </select>
          </HelpLabel>
        )}
        <HelpLabel help="workspace.llmRubric" label={t('judge.rubric')} className="block text-xs">
          <textarea
            className="input mt-1 w-full"
            rows={4}
            maxLength={2000}
            value={rubric}
            placeholder={t('judge.rubricPlaceholder')}
            onChange={(e) => setRubric(e.target.value)}
          />
        </HelpLabel>
        <div className="grid gap-3 sm:grid-cols-2">
          <HelpLabel help="deploy.genaiJudgeName" label={t('judge.name')} className="block text-xs">
            <input
              className="input mt-1 w-full"
              value={name}
              maxLength={60}
              placeholder={t('judge.namePlaceholder')}
              onChange={(e) => setName(e.target.value)}
            />
          </HelpLabel>
          <HelpLabel help="workspace.llmRunBudget" label={t('judge.budget')} className="block text-xs">
            <input
              className="input mt-1 w-full"
              type="number"
              inputMode="decimal"
              min={0}
              step="0.01"
              max={config.judge_max_budget_usd}
              value={budget}
              onChange={(e) => setBudget(e.target.value)}
            />
            <span className="hint mt-1 block">{t('judge.budgetHint', { max: config.judge_max_budget_usd })}</span>
          </HelpLabel>
        </div>
        {!budgetOk && <p className="error">{t('judge.badBudget', { max: config.judge_max_budget_usd })}</p>}
        {start.isError && (
          <p role="alert" className="error">
            {errorMessage(start.error)}
          </p>
        )}
      </div>
    </Dialog>
  );
}

export interface EvalSetDialogProps {
  open: boolean;
  onClose: () => void;
  wsId: string;
  traceIds: string[];
}

export function EvalSetDialog({ open, onClose, wsId, traceIds }: EvalSetDialogProps) {
  const { t } = useTranslation('genai');
  const qc = useQueryClient();
  const sets = useQuery({ queryKey: ['llm-eval-sets', wsId], queryFn: () => evalApi.sets(wsId) });
  const list = sets.data ?? [];
  const [mode, setMode] = useState<'existing' | 'new' | null>(null);
  const effective = mode ?? (sets.data && list.length === 0 ? 'new' : 'existing');
  const [setId, setSetId] = useState('');
  const [name, setName] = useState('');
  const [expected, setExpected] = useState<ToEvalSet['expected']>('feedback');
  const chosenSet = setId || list[0]?.id || '';
  const add = useMutation({
    mutationFn: () =>
      genaiApi.toEvalSet(wsId, {
        trace_ids: traceIds,
        expected,
        ...(effective === 'existing' ? { set_id: chosenSet } : { name: name.trim() }),
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['llm-eval-sets', wsId] });
    },
  });
  const done = add.data;
  const ready = (effective === 'existing' ? !!chosenSet : name.trim() !== '') && !add.isPending && !done;
  const opts: ToEvalSet['expected'][] = ['feedback', 'output', 'none'];

  return (
    <Dialog
      open={open}
      onClose={onClose}
      size="md"
      title={t('toSet.title')}
      footer={
        done ? (
          <button type="button" className="btn-primary" onClick={onClose}>
            {t('actions.close')}
          </button>
        ) : (
          <>
            <button type="button" className="btn-secondary" onClick={onClose}>
              {t('actions.cancel')}
            </button>
            <button type="button" className="btn-primary" disabled={!ready} onClick={() => add.mutate()}>
              {t('toSet.add')}
            </button>
          </>
        )
      }
    >
      <div className="space-y-3">
        <p className="hint">
          {t('toSet.intro')} <HelpTip id="workspace.llmTestSet" />
        </p>
        <p className="text-sm font-medium">{t('toSet.count', { count: traceIds.length })}</p>
        {done ? (
          <p role="status" className="pill-success">
            {t('toSet.done', { added: done.added, skipped: done.skipped, name: done.set_name })}
          </p>
        ) : (
          <>
            <fieldset className="space-y-2">
              <legend className="text-xs font-medium">{t('toSet.target')}</legend>
              <div className="flex items-center gap-1">
                <label className="flex items-center gap-2 text-sm">
                <input
                  type="radio"
                  name="genai-set-mode"
                  checked={effective === 'existing'}
                  disabled={sets.data !== undefined && list.length === 0}
                  onChange={() => setMode('existing')}
                />
                {t('toSet.existing')}
              </label>
                <HelpTip id="workspace.llmTestSet" />
              </div>
              {effective === 'existing' && list.length > 0 && (
                <select
                  className="input w-full"
                  aria-label={t('toSet.pick')}
                  value={chosenSet}
                  onChange={(e) => setSetId(e.target.value)}
                >
                  {list.map((s) => (
                    <option key={s.id} value={s.id} data-i18n-ignore>
                      {s.name}
                    </option>
                  ))}
                </select>
              )}
              {sets.data && list.length === 0 && <p className="hint">{t('toSet.noSets')}</p>}
              <div className="flex items-center gap-1">
                <label className="flex items-center gap-2 text-sm">
                <input type="radio" name="genai-set-mode" checked={effective === 'new'} onChange={() => setMode('new')} />
                {t('toSet.new')}
              </label>
                <HelpTip id="workspace.llmTestSet" />
              </div>
              {effective === 'new' && (
                <input
                  className="input w-full"
                  aria-label={t('toSet.name')}
                  placeholder={t('toSet.name')}
                  maxLength={80}
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                />
              )}
            </fieldset>
            <fieldset className="space-y-1">
              <legend className="text-xs font-medium">
                <span className="inline-flex items-center gap-1">
                  {t('toSet.expected')} <HelpTip id="workspace.genaiExpected" />
                </span>
              </legend>
              {opts.map((o) => (
                <div className="flex items-center gap-1">
                  <label key={o} className="flex items-center gap-2 text-sm">
                  <input type="radio" name="genai-set-expected" checked={expected === o} onChange={() => setExpected(o)} />
                  {t(`toSet.expectedOpt.${o}`)}
                </label>
                  <HelpTip id="workspace.genaiExpected" />
                </div>
              ))}
            </fieldset>
          </>
        )}
        {add.isError && (
          <p role="alert" className="error">
            {errorMessage(add.error)}
          </p>
        )}
      </div>
    </Dialog>
  );
}

function JobLine({ job, canWrite }: { job: JudgeJob; canWrite: boolean }) {
  const { t } = useTranslation('genai');
  const qc = useQueryClient();
  const errorText = useJobErrorText();
  const cancel = useMutation({
    mutationFn: () => genaiApi.cancelJudge(job.id),
    onSuccess: (j) => {
      qc.setQueryData(['genai-judge-job', job.id], j);
      void qc.invalidateQueries({ queryKey: ['genai-judge-jobs', job.workspace_id] });
    },
  });
  const active = isActiveJob(job);
  const pct = job.total ? Math.round(((job.done + job.failed) / job.total) * 100) : 0;
  const tone =
    job.status === 'succeeded'
      ? 'pill-success'
      : job.status === 'failed'
        ? 'pill-danger'
        : job.status === 'partial'
          ? 'pill-warn'
          : active
            ? 'pill-accent'
            : 'pill-neutral';
  return (
    <div className="space-y-1.5">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="font-medium" data-i18n-ignore>
          {job.name ?? '-'}
        </span>
        <span className={tone}>{t(`judge.statusLabel.${job.status}`)}</span>
        {job.endpoint && (
          <span className="font-mono text-xs text-ink-500" data-i18n-ignore>
            {job.endpoint}
          </span>
        )}
        <span className="text-xs text-ink-500">{formatRelativeTime(job.created_at)}</span>
        {canWrite && active && (
          <button type="button" className="btn-ghost ml-auto text-xs" disabled={cancel.isPending} onClick={() => cancel.mutate()}>
            {t('judge.cancel')}
          </button>
        )}
      </div>
      <div
        role="progressbar"
        aria-label={t('judge.progressLabel', { name: job.name ?? '' })}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={pct}
        className="h-1.5 overflow-hidden rounded-full bg-ink-100 dark:bg-ink-800"
      >
        <div className={`h-full rounded-full ${active ? 'bg-accent-500' : 'bg-ink-400'}`} style={{ width: `${pct}%` }} />
      </div>
      <p className="text-xs tabular-nums text-ink-600 dark:text-ink-300">
        {t('judge.progress', { done: job.done, failed: job.failed, total: job.total })}
        {' - '}
        {t('judge.spent', { spent: usd(job.spent_usd), budget: usd(job.budget_usd) })}
      </p>
      {job.error_code && <p className="text-xs text-warn-700 dark:text-warn-400">{errorText(job.error_code)}</p>}
      {cancel.isError && (
        <p role="alert" className="error">
          {errorMessage(cancel.error)}
        </p>
      )}
    </div>
  );
}

/** A judge run being watched: polls until it leaves queued/running, then refreshes the trace list. */
export function JudgeProgress({ jobId, canWrite, onDismiss }: { jobId: string; canWrite: boolean; onDismiss: () => void }) {
  const { t } = useTranslation('genai');
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ['genai-judge-job', jobId],
    queryFn: () => genaiApi.judgeJob(jobId),
    refetchInterval: (query) => (query.state.data && !isActiveJob(query.state.data) ? false : 2000),
  });
  const job = q.data;
  const finished = !!job && !isActiveJob(job);
  const notified = useRef(false);
  useEffect(() => {
    if (finished && !notified.current && job) {
      notified.current = true;
      void qc.invalidateQueries({ queryKey: ['genai-traces', job.workspace_id] });
      void qc.invalidateQueries({ queryKey: ['genai-judge-jobs', job.workspace_id] });
    }
  }, [finished, job, qc]);
  if (q.isError) return <p role="alert" className="error">{errorMessage(q.error)}</p>;
  if (!job) return null;
  return (
    <div className="card space-y-2" role="status">
      <div className="flex items-center justify-between gap-2">
        <h3 className="flex items-center gap-1.5 text-sm font-semibold">
          <Gavel className="h-4 w-4" aria-hidden />
          {t('judge.watching')}
        </h3>
        {finished && (
          <button type="button" className="btn-ghost text-xs" onClick={onDismiss}>
            {t('actions.close')}
          </button>
        )}
      </div>
      <JobLine job={job} canWrite={canWrite} />
    </div>
  );
}

/** Recent judge runs of the workspace. */
export function JudgeRuns({ wsId, canWrite }: { wsId: string; canWrite: boolean }) {
  const { t } = useTranslation('genai');
  const q = useQuery({
    queryKey: ['genai-judge-jobs', wsId],
    queryFn: () => genaiApi.judgeJobs(wsId),
    refetchInterval: (query) => (query.state.data?.some(isActiveJob) ? 4000 : false),
  });
  const jobs = q.data ?? [];
  return (
    <section aria-labelledby="genai-judges-h" className="space-y-2">
      <h3 id="genai-judges-h" className="text-sm font-semibold">
        {t('judge.runs')} <HelpTip id="workspace.genaiJudge" />
      </h3>
      {q.isError && <p role="alert" className="error">{errorMessage(q.error)}</p>}
      {q.data && jobs.length === 0 && <p className="hint">{t('judge.noRuns')}</p>}
      <ul className="space-y-2">
        {jobs.map((j) => (
          <li key={j.id} className="card-tight">
            <JobLine job={j} canWrite={canWrite} />
          </li>
        ))}
      </ul>
    </section>
  );
}
