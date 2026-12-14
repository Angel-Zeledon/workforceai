/**
 * Evaluations: task sets (input, expected answer, checks, rubric, trajectory rules), "evaluate
 * version N", and the per-task results. Evaluation runs never change anything: tools that are not
 * read-only are recorded and shown to the model as simulated.
 */
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Plus, Trash2 } from 'lucide-react';
import {
  agentShipApi,
  EVAL_CHECK_TYPES,
  type AgentCatalog,
  type AgentVersion,
  type EvalCase,
  type EvalCheck,
  type EvalCheckType,
  type EvalRun,
  type EvalSet,
} from '@/api/agentrt';
import { Dialog } from '@/components/Dialog';
import { caseToDraft, draftToCase, emptyDraft, type CaseDraft } from './evalDraft';
import { HelpTip } from '@/components/ui/HelpTip';
import { formatDateTime, formatInteger } from '@/i18n/format';
import { ErrorLine, Field, StatusText, Th } from './shipCommon';
import { codeText, inputCls, monoCls, rowCls, tableCls, theadCls, usd, useShipT } from './shipHelpers';
import { useConfirmAction } from '@/components/useConfirmAction';

// ------------------------------------------------------------------ check editor

function CheckRow({
  id,
  check,
  onChange,
  onRemove,
}: {
  id: string;
  check: EvalCheck;
  onChange: (c: EvalCheck) => void;
  onRemove: () => void;
}) {
  const tt = useShipT();
  const [schemaText, setSchemaText] = useState(check.schema ? JSON.stringify(check.schema) : '');
  return (
    <div className="flex flex-wrap items-end gap-2 rounded border border-ink-100 p-2 dark:border-ink-800">
      <div className="w-40">
        <Field label={tt('evals.check.type')} htmlFor={`${id}-type`} help="workspace.agentShipEvalChecks">
          <select
            id={`${id}-type`}
            className={inputCls}
            value={check.type}
            onChange={(e) => onChange({ type: e.target.value as EvalCheckType })}
          >
            {EVAL_CHECK_TYPES.map((c) => (
              <option key={c} value={c}>
                {tt(`evals.checkType.${c}`)}
              </option>
            ))}
          </select>
        </Field>
      </div>
      {check.type === 'contains' ? (
        <div className="w-56">
          <Field label={tt('evals.check.value')} htmlFor={`${id}-value`} help="workspace.agentShipEvalCheckValue">
            <input
              id={`${id}-value`}
              className={inputCls}
              value={check.value ?? ''}
              onChange={(e) => onChange({ ...check, value: e.target.value || undefined })}
            />
          </Field>
        </div>
      ) : null}
      {check.type === 'regex' ? (
        <div className="w-56">
          <Field label={tt('evals.check.pattern')} htmlFor={`${id}-pattern`} help="workspace.agentShipEvalCheckValue">
            <input
              id={`${id}-pattern`}
              className={monoCls}
              value={check.pattern ?? ''}
              onChange={(e) => onChange({ ...check, pattern: e.target.value })}
            />
          </Field>
        </div>
      ) : null}
      {check.type === 'json_schema' ? (
        <div className="min-w-[16rem] flex-1">
          <Field label={tt('evals.check.schema')} htmlFor={`${id}-schema`} help="workspace.agentShipOutputSchema">
            <input
              id={`${id}-schema`}
              className={monoCls}
              value={schemaText}
              onChange={(e) => {
                setSchemaText(e.target.value);
                try {
                  const s = JSON.parse(e.target.value) as unknown;
                  if (s && typeof s === 'object' && !Array.isArray(s)) onChange({ ...check, schema: s as Record<string, unknown> });
                } catch {
                  /* keep the last valid schema until the text parses */
                }
              }}
            />
          </Field>
        </div>
      ) : null}
      {check.type === 'numeric' ? (
        <>
          <div className="w-28">
            <Field label={tt('evals.check.absTol')} htmlFor={`${id}-abs`} help="workspace.agentShipEvalCheckTolerance">
              <input
                id={`${id}-abs`}
                type="number"
                min={0}
                step="any"
                className={inputCls}
                value={check.abs_tol ?? 0}
                onChange={(e) => onChange({ ...check, abs_tol: Math.max(0, Number(e.target.value) || 0) })}
              />
            </Field>
          </div>
          <div className="w-28">
            <Field label={tt('evals.check.relTol')} htmlFor={`${id}-rel`} help="workspace.agentShipEvalCheckTolerance">
              <input
                id={`${id}-rel`}
                type="number"
                min={0}
                step="any"
                className={inputCls}
                value={check.rel_tol ?? 0}
                onChange={(e) => onChange({ ...check, rel_tol: Math.max(0, Number(e.target.value) || 0) })}
              />
            </Field>
          </div>
        </>
      ) : null}
      {check.type === 'exact' || check.type === 'contains' || check.type === 'regex' ? (
        <div className="flex items-center gap-1 pb-1.5 text-[12.5px]">
          <input
            id={`${id}-case`}
            type="checkbox"
            checked={check.ignore_case ?? true}
            onChange={(e) => onChange({ ...check, ignore_case: e.target.checked })}
          />
          <label htmlFor={`${id}-case`}>{tt('evals.check.ignoreCase')}</label>
          <HelpTip id="workspace.agentShipEvalChecks" />
        </div>
      ) : null}
      <button type="button" className="btn-ghost ml-auto" aria-label={tt('evals.removeCheck')} onClick={onRemove}>
        <Trash2 className="h-4 w-4" aria-hidden />
      </button>
    </div>
  );
}

function CaseEditor({
  index,
  draft,
  onChange,
  onRemove,
}: {
  index: number;
  draft: CaseDraft;
  onChange: (d: CaseDraft) => void;
  onRemove: () => void;
}) {
  const tt = useShipT();
  const id = `case-${index}`;
  const set = (patch: Partial<CaseDraft>) => onChange({ ...draft, ...patch });
  return (
    <li className="space-y-2 rounded-md border border-ink-200 p-3 dark:border-ink-700">
      <div className="flex items-center gap-2">
        <strong className="text-[13px]">{tt('evals.task', { n: index + 1 })}</strong>
        <button type="button" className="btn-ghost ml-auto text-red-600 dark:text-red-400" onClick={onRemove}>
          {tt('evals.removeTask')}
        </button>
      </div>
      <Field label={tt('evals.input')} htmlFor={`${id}-input`} help="workspace.agentShipEvalInput">
        <textarea
          id={`${id}-input`}
          className={`${draft.inputJson ? monoCls : inputCls} min-h-[3rem]`}
          value={draft.inputText}
          onChange={(e) => set({ inputText: e.target.value })}
        />
      </Field>
      <div className="flex items-center gap-1 text-[12.5px]">
        <input id={`${id}-json`} type="checkbox" checked={draft.inputJson} onChange={(e) => set({ inputJson: e.target.checked })} />
        <label htmlFor={`${id}-json`}>{tt('evals.inputIsJson')}</label>
        <HelpTip id="workspace.agentShipEvalInput" />
      </div>
      <Field label={tt('evals.expected')} htmlFor={`${id}-expected`} help="workspace.agentShipEvalExpected">
        <input id={`${id}-expected`} className={inputCls} value={draft.expected} onChange={(e) => set({ expected: e.target.value })} />
      </Field>
      <div className="space-y-1">
        <p className="flex items-center gap-1 text-[12.5px] font-medium">
          {tt('evals.checks')} <HelpTip id="workspace.agentShipEvalChecks" />
        </p>
        {draft.checks.map((c, i) => (
          <CheckRow
            key={i}
            id={`${id}-check-${i}`}
            check={c}
            onChange={(next) => set({ checks: draft.checks.map((x, j) => (j === i ? next : x)) })}
            onRemove={() => set({ checks: draft.checks.filter((_, j) => j !== i) })}
          />
        ))}
        <button
          type="button"
          className="btn-ghost inline-flex items-center gap-1"
          disabled={draft.checks.length >= 10}
          onClick={() => set({ checks: [...draft.checks, { type: 'contains' }] })}
        >
          <Plus className="h-3.5 w-3.5" aria-hidden />
          {tt('evals.addCheck')}
        </button>
      </div>
      <Field label={tt('evals.rubric')} htmlFor={`${id}-rubric`} help="workspace.agentShipEvalRubric" hint={tt('evals.rubricHint')}>
        <textarea
          id={`${id}-rubric`}
          className={`${inputCls} min-h-[2.5rem]`}
          maxLength={2000}
          value={draft.rubric}
          onChange={(e) => set({ rubric: e.target.value })}
        />
      </Field>
      <div className="grid gap-3 sm:grid-cols-3">
        <Field label={tt('evals.required')} htmlFor={`${id}-req`} help="workspace.agentShipEvalRequiredTools" hint={tt('evals.namesHint')}>
          <input id={`${id}-req`} className={monoCls} value={draft.required} onChange={(e) => set({ required: e.target.value })} />
        </Field>
        <Field label={tt('evals.forbidden')} htmlFor={`${id}-forb`} help="workspace.agentShipEvalForbiddenTools" hint={tt('evals.globsHint')}>
          <input id={`${id}-forb`} className={monoCls} value={draft.forbidden} onChange={(e) => set({ forbidden: e.target.value })} />
        </Field>
        <Field label={tt('evals.maxSteps')} htmlFor={`${id}-steps`} help="workspace.agentShipEvalMaxSteps">
          <input
            id={`${id}-steps`}
            type="number"
            min={1}
            max={500}
            className={inputCls}
            value={draft.maxSteps}
            onChange={(e) => set({ maxSteps: e.target.value })}
          />
        </Field>
      </div>
    </li>
  );
}

function SetDialog({
  wsId,
  agentId,
  editing,
  endpoints,
  onClose,
}: {
  wsId: string;
  agentId: string;
  editing: EvalSet | null;
  endpoints: string[];
  onClose: () => void;
}) {
  const tt = useShipT();
  const qc = useQueryClient();
  const [name, setName] = useState(editing?.name ?? '');
  const [description, setDescription] = useState(editing?.description ?? '');
  const [threshold, setThreshold] = useState(editing?.pass_threshold ?? 0.8);
  const [judge, setJudge] = useState(editing?.judge_endpoint ?? '');
  const [drafts, setDrafts] = useState<CaseDraft[]>(editing ? editing.cases.map(caseToDraft) : [emptyDraft()]);
  const [importText, setImportText] = useState('');
  const [importError, setImportError] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: () => {
      const cases: EvalCase[] = [];
      for (const [i, d] of drafts.entries()) {
        const c = draftToCase(d);
        if (c instanceof Error) throw new Error(tt('evals.inputInvalid', { n: i + 1 }));
        cases.push(c);
      }
      const body = { description: description || null, cases, pass_threshold: threshold, judge_endpoint: judge || null };
      return editing ? agentShipApi.patchEvalSet(wsId, editing.id, body) : agentShipApi.createEvalSet(wsId, agentId, { name: name.trim(), ...body });
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['agent-eval-sets', wsId, agentId] });
      onClose();
    },
  });
  const doImport = () => {
    try {
      const parsed = JSON.parse(importText) as unknown;
      const arr = Array.isArray(parsed) ? parsed : (parsed as { cases?: unknown })?.cases;
      if (!Array.isArray(arr) || arr.some((c) => !c || typeof c !== 'object' || !('input' in (c as object)))) {
        setImportError(tt('evals.importShape'));
        return;
      }
      setDrafts((arr as EvalCase[]).map(caseToDraft));
      setImportError(null);
      setImportText('');
    } catch (e) {
      setImportError(tt('builder.jsonInvalid', { reason: e instanceof Error ? e.message : String(e) }));
    }
  };
  return (
    <Dialog
      open
      onClose={onClose}
      title={editing ? tt('evals.editSet', { name: editing.name }) : tt('evals.newSet')}
      size="xl"
      footer={
        <button
          type="button"
          className="btn-primary"
          disabled={save.isPending || (!editing && !name.trim()) || drafts.length === 0}
          onClick={() => save.mutate()}
        >
          {save.isPending ? tt('common.saving') : tt('common.save')}
        </button>
      }
    >
      <div className="space-y-4">
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label={tt('evals.name')} htmlFor="es-name" help="workspace.agentShipEvalSet">
            <input id="es-name" className={inputCls} maxLength={120} disabled={!!editing} value={name} onChange={(e) => setName(e.target.value)} />
          </Field>
          <Field label={tt('evals.description')} htmlFor="es-desc" help="workspace.agentShipDescription">
            <input id="es-desc" className={inputCls} maxLength={2000} value={description} onChange={(e) => setDescription(e.target.value)} />
          </Field>
          <Field label={tt('evals.threshold')} htmlFor="es-th" help="workspace.agentShipEvalThreshold">
            <input
              id="es-th"
              type="number"
              min={0}
              max={1}
              step={0.05}
              className={inputCls}
              value={threshold}
              onChange={(e) => setThreshold(Math.max(0, Math.min(1, Number(e.target.value) || 0)))}
            />
          </Field>
          <Field label={tt('evals.judge')} htmlFor="es-judge" help="workspace.agentShipEvalJudge">
            <select id="es-judge" className={inputCls} value={judge} onChange={(e) => setJudge(e.target.value)}>
              <option value="">{tt('evals.noJudge')}</option>
              {endpoints.map((n) => (
                <option key={n} value={n}>
                  {n}
                </option>
              ))}
              {judge && !endpoints.includes(judge) ? <option value={judge}>{judge}</option> : null}
            </select>
          </Field>
        </div>
        <ol className="space-y-3">
          {drafts.map((d, i) => (
            <CaseEditor
              key={i}
              index={i}
              draft={d}
              onChange={(next) => setDrafts((cur) => cur.map((x, j) => (j === i ? next : x)))}
              onRemove={() => setDrafts((cur) => cur.filter((_, j) => j !== i))}
            />
          ))}
        </ol>
        <button type="button" className="btn-secondary inline-flex items-center gap-1" onClick={() => setDrafts((cur) => [...cur, emptyDraft()])}>
          <Plus className="h-4 w-4" aria-hidden />
          {tt('evals.addTask')}
        </button>
        <details className="rounded-md border border-ink-200 p-3 dark:border-ink-700">
          <summary className="cursor-pointer text-[13px] font-medium">{tt('evals.import')}</summary>
          <div className="mt-2 space-y-2">
            <Field label={tt('evals.importLabel')} htmlFor="es-import" help="workspace.agentShipEvalImport" hint={tt('evals.importHint')}>
              <textarea
                id="es-import"
                className={`${monoCls} min-h-[6rem]`}
                spellCheck={false}
                value={importText}
                onChange={(e) => setImportText(e.target.value)}
              />
            </Field>
            <button type="button" className="btn-secondary" disabled={!importText.trim()} onClick={doImport}>
              {tt('evals.importButton')}
            </button>
            {importError ? (
              <p role="alert" className="text-[12px] text-red-600 dark:text-red-400">
                {importError}
              </p>
            ) : null}
          </div>
        </details>
        <ErrorLine error={save.error} />
      </div>
    </Dialog>
  );
}

// ------------------------------------------------------------------ results

const CHECK_TYPE_KEYS = new Set<string>([...EVAL_CHECK_TYPES, 'finished', 'required_tool', 'forbidden_tool', 'max_steps', 'judge']);

export function EvalRunDetail({ wsId, runId }: { wsId: string; runId: string }) {
  const tt = useShipT();
  const run = useQuery({
    queryKey: ['agent-eval-run', wsId, runId],
    queryFn: () => agentShipApi.evalRun(wsId, runId),
    refetchInterval: (q) => (q.state.data && ['running', 'scoring'].includes(q.state.data.status) ? 2000 : false),
  });
  const r = run.data;
  if (!r) return run.isError ? <ErrorLine error={run.error} /> : <p className="hint">{tt('common.loading')}</p>;
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2 text-[13px]">
        <StatusText status={r.status} />
        <span>{tt('common.versionN', { version: r.version })}</span>
        <span className="hint">
          {tt('evals.scoreLine', {
            score: r.score != null ? r.score.toFixed(3) : '—',
            threshold: r.threshold.toFixed(2),
            passed: r.passed_cases ?? 0,
            total: r.total_cases,
          })}
        </span>
        {r.error_code ? <span className="text-red-600 dark:text-red-400">{codeText(r.error_code)}</span> : null}
      </div>
      {r.results.length === 0 ? <p className="hint">{tt('evals.noResults')}</p> : null}
      {r.results.map((task) => (
        <section key={task.index} className="rounded-md border border-ink-200 p-2 dark:border-ink-700">
          <div className="flex flex-wrap items-center gap-2 text-[13px]">
            <strong>{tt('evals.task', { n: task.index + 1 })}</strong>
            <span className={task.passed ? 'pill-success' : 'pill-danger'}>{task.passed ? tt('evals.pass') : tt('evals.fail')}</span>
            <span className="hint">{tt('evals.taskScore', { score: task.score.toFixed(2) })}</span>
            {task.steps != null ? <span className="hint">{tt('evals.taskSteps', { count: task.steps })}</span> : null}
          </div>
          <table className={`${tableCls} mt-2`}>
            <thead className={theadCls}>
              <tr>
                <Th help="workspace.agentShipEvalChecks">{tt('evals.col.check')}</Th>
                <Th help="workspace.agentShipEvalResult">{tt('evals.col.result')}</Th>
                <Th help="workspace.agentShipEvalDetail">{tt('evals.col.detail')}</Th>
              </tr>
            </thead>
            <tbody>
              {task.checks.map((c, i) => (
                <tr key={i} className={rowCls}>
                  <td className="px-2 py-1">
                    {CHECK_TYPE_KEYS.has(c.type) ? tt(`evals.checkType.${c.type}`) : c.type}
                    {c.tool ? (
                      <code className="ml-1" data-i18n-ignore>
                        {c.tool}
                      </code>
                    ) : null}
                  </td>
                  <td className="px-2 py-1">
                    <span className={c.passed ? 'pill-success' : 'pill-danger'}>{c.passed ? tt('evals.pass') : tt('evals.fail')}</span>
                  </td>
                  <td className="px-2 py-1 text-[12px]">
                    {c.detail ? (codeText(c.detail) ?? c.detail) : '—'}
                    {c.score != null ? ` (${c.score.toFixed(2)})` : ''}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      ))}
    </div>
  );
}

// ------------------------------------------------------------------ the tab

export function EvalsTab({
  wsId,
  agentId,
  versions,
  latest,
  catalog,
  canWrite,
}: {
  wsId: string;
  agentId: string;
  versions: AgentVersion[];
  latest: number;
  catalog: AgentCatalog | undefined;
  canWrite: boolean;
}) {
  const { ask, dialog: confirmDialog } = useConfirmAction();
  const tt = useShipT();
  const qc = useQueryClient();
  const [dialog, setDialog] = useState<{ editing: EvalSet | null } | null>(null);
  const [evalVersion, setEvalVersion] = useState<Record<string, number>>({});
  const [openRun, setOpenRun] = useState<string | null>(null);
  const sets = useQuery({ queryKey: ['agent-eval-sets', wsId, agentId], queryFn: () => agentShipApi.evalSets(wsId, agentId) });
  const runs = useQuery({
    queryKey: ['agent-eval-runs', wsId, agentId],
    queryFn: () => agentShipApi.evalRuns(wsId, agentId),
    refetchInterval: (q) => ((q.state.data ?? []).some((r: EvalRun) => r.status === 'running' || r.status === 'scoring') ? 3000 : false),
  });
  const start = useMutation({
    mutationFn: ({ setId, version }: { setId: string; version: number }) => agentShipApi.startEval(wsId, setId, version),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['agent-eval-runs', wsId, agentId] }),
  });
  const remove = useMutation({
    mutationFn: (id: string) => agentShipApi.deleteEvalSet(wsId, id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['agent-eval-sets', wsId, agentId] }),
  });
  const setName = (id: string) => (sets.data ?? []).find((s) => s.id === id)?.name ?? id.slice(0, 8);
  const endpoints = (catalog?.resources?.llm_endpoints ?? []).map((e) => e.name);
  const runRows = runs.data ?? [];
  return (
    <>
      {confirmDialog}
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex items-start gap-1">
          <p className="hint max-w-3xl">{tt('evals.intro')}</p>
          <HelpTip id="workspace.agentShipEvals" />
        </div>
        {canWrite ? (
          <button type="button" className="btn-primary inline-flex items-center gap-1" onClick={() => setDialog({ editing: null })}>
            <Plus className="h-4 w-4" aria-hidden />
            {tt('evals.newSet')}
          </button>
        ) : null}
      </div>

      <ErrorLine error={sets.error ?? start.error ?? remove.error} />
      {!sets.isLoading && (sets.data ?? []).length === 0 ? <p className="hint">{tt('evals.noSets')}</p> : null}
      <ul className="space-y-2">
        {(sets.data ?? []).map((s) => {
          const v = evalVersion[s.id] ?? latest;
          return (
            <li key={s.id} className="flex flex-wrap items-center gap-3 rounded-md border border-ink-200 p-3 text-[13px] dark:border-ink-700">
              <div className="min-w-0 flex-1">
                <strong>{s.name}</strong>
                <span className="hint block">
                  {tt('evals.setSummary', { count: s.cases.length, threshold: s.pass_threshold.toFixed(2) })}
                  {s.judge_endpoint ? ` · ${tt('evals.judgeIs', { name: s.judge_endpoint })}` : ''}
                </span>
              </div>
              {canWrite ? (
                <div className="flex flex-wrap items-center gap-2">
                  <select
                    aria-label={tt('evals.versionToEvaluate')}
                    className={`${inputCls} w-auto`}
                    value={v}
                    onChange={(e) => setEvalVersion((cur) => ({ ...cur, [s.id]: Number(e.target.value) }))}
                  >
                    {versions.map((ver) => (
                      <option key={ver.version} value={ver.version}>
                        {tt('common.versionN', { version: ver.version })}
                      </option>
                    ))}
                  </select>
                  <HelpTip id="workspace.agentShipEvalRun" />
                  <button
                    type="button"
                    className="btn-primary"
                    disabled={start.isPending}
                    onClick={() => start.mutate({ setId: s.id, version: v })}
                  >
                    {tt('evals.evaluate', { version: v })}
                  </button>
                  <button type="button" className="btn-ghost" onClick={() => setDialog({ editing: s })}>
                    {tt('common.edit')}
                  </button>
                  <button
                    type="button"
                    className="btn-ghost text-red-600 dark:text-red-400"
                    onClick={() => {
                      ask({ kind: 'delete', name: s.name, body: tt('evals.confirmDelete', { name: s.name }), onConfirm: () => remove.mutate(s.id) });
                    }}
                  >
                    {tt('common.delete')}
                  </button>
                </div>
              ) : null}
            </li>
          );
        })}
      </ul>

      <section className="space-y-2">
        <h3 className="flex items-center gap-1 text-sm font-semibold">
          {tt('evals.runs')} <HelpTip id="workspace.agentShipEvalRun" />
        </h3>
        <ErrorLine error={runs.error} />
        {!runs.isLoading && runRows.length === 0 ? <p className="hint">{tt('evals.noRuns')}</p> : null}
        {runRows.length > 0 ? (
          <div className="overflow-x-auto">
            <table className={tableCls}>
              <thead className={theadCls}>
                <tr>
                  <Th help="workspace.agentShipColCreated">{tt('evals.col.created')}</Th>
                  <Th help="workspace.agentShipEvalSet">{tt('evals.col.set')}</Th>
                  <Th help="workspace.agentVersion">{tt('evals.col.version')}</Th>
                  <Th help="workspace.agentShipColStatus">{tt('evals.col.status')}</Th>
                  <Th help="workspace.agentShipEvalScore" right>
                    {tt('evals.col.score')}
                  </Th>
                  <Th help="workspace.agentShipEvalResult" right>
                    {tt('evals.col.passed')}
                  </Th>
                  <Th help="workspace.agentShipColCost" right>
                    {tt('evals.col.cost')}
                  </Th>
                </tr>
              </thead>
              <tbody>
                {runRows.map((r) => (
                  <tr key={r.id} className={rowCls}>
                    <td className="px-2 py-1.5">
                      <button type="button" className="text-accent-700 underline dark:text-accent-300" onClick={() => setOpenRun(r.id)}>
                        {formatDateTime(r.created_at)}
                      </button>
                    </td>
                    <td className="px-2 py-1.5">{setName(r.eval_set_id)}</td>
                    <td className="px-2 py-1.5">{tt('common.versionN', { version: r.version })}</td>
                    <td className="px-2 py-1.5">
                      <StatusText status={r.status} />
                    </td>
                    <td className="px-2 py-1.5 text-right tabular-nums">{r.score != null ? r.score.toFixed(3) : '—'}</td>
                    <td className="px-2 py-1.5 text-right tabular-nums">
                      {formatInteger(r.passed_cases ?? 0)} / {formatInteger(r.total_cases)}
                    </td>
                    <td className="px-2 py-1.5 text-right tabular-nums">{usd(r.cost_usd)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
      </section>

      {dialog ? (
        <SetDialog
          key={dialog.editing?.id ?? 'new'}
          wsId={wsId}
          agentId={agentId}
          editing={dialog.editing}
          endpoints={endpoints}
          onClose={() => setDialog(null)}
        />
      ) : null}
      <Dialog open={!!openRun} onClose={() => setOpenRun(null)} title={tt('evals.runDetail')} size="xl">
        {openRun ? <EvalRunDetail wsId={wsId} runId={openRun} /> : null}
      </Dialog>
    </div>
    </>
  );
}
