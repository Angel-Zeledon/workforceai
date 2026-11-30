/**
 * "Describe what you want to predict" box of the New pipeline dialog.
 *
 * The user writes a goal in plain words; the server answers with an advisory
 * proposal (task, target, columns to leave out with reasons, a matching case,
 * models). It is shown as editable choices. Nothing is saved or run: "Use this
 * proposal" only hands the choices to the dialog, whose normal "Create
 * pipeline" button does the validated create.
 */

import { useMemo, useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { AlertTriangle, Sparkles, X } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { copilotApi, type CopilotResponse } from '@/api/copilot';
import { errorMessage } from '@/api/client';
import { Button } from '@/components/ui/Button';
import { Checkbox } from '@/components/ui/Checkbox';
import { Select } from '@/components/ui/Select';
import { WithHelp } from '@/components/ui/HelpTip';
import { newStepId } from '@/components/PipelineStudio.helpers';
import type { PipelineSpecStep, TaskType } from '@/api/types';

export const GOAL_MAX = 1000;
const TASKS: TaskType[] = ['classification', 'regression', 'clustering', 'anomaly', 'time_series'];
const UNSUPERVISED: TaskType[] = ['clustering', 'anomaly'];

/** What the dialog keeps from an applied proposal. */
export interface AppliedProposal {
  consultationId: string;
  name: string;
  task: TaskType;
  target: string;
  steps: PipelineSpecStep[];
  modelSelection: Record<string, unknown>;
}

/** The step list to create: one drop step for the kept-out columns, then the proposed steps. */
export function buildSteps(
  proposal: CopilotResponse['proposal'],
  dropped: string[],
): PipelineSpecStep[] {
  const gone = new Set(dropped);
  const rest = proposal.steps
    .map((s) => ({ ...s, columns: s.columns.filter((c) => !gone.has(c)) }))
    .filter((s) => s.columns.length > 0);
  const drop = dropped.length
    ? [{ id: newStepId(), type: 'drop_columns', columns: dropped, params: {}, enabled: true }]
    : [];
  return [...drop, ...rest] as PipelineSpecStep[];
}

const KNOWN_FLAGS = new Set([
  'no_target_found',
  'no_task_found',
  'target_looks_continuous',
  'target_not_numeric_for_regression',
  'target_has_many_missing_values',
  'target_chosen_by_rules',
  'small_sample',
  'target_leakage_suspected',
  'class_imbalance',
]);

export function CopilotBox({
  wsId,
  dataSourceId,
  onApply,
  onDiscard,
}: {
  wsId: string;
  dataSourceId: string;
  onApply: (p: AppliedProposal) => void;
  onDiscard?: () => void;
}) {
  const { t } = useTranslation('studio');
  const [goal, setGoal] = useState('');
  const [includeSample, setIncludeSample] = useState(true);
  const [result, setResult] = useState<CopilotResponse | null>(null);
  const [task, setTask] = useState<TaskType | ''>('');
  const [target, setTarget] = useState('');
  const [dropped, setDropped] = useState<string[]>([]);
  const [applied, setApplied] = useState(false);

  const propose = useMutation({
    mutationFn: () =>
      copilotApi.propose({
        workspace_id: wsId,
        data_source_id: dataSourceId,
        goal: goal.trim(),
        include_sample: includeSample,
      }),
    onSuccess: (r) => {
      setResult(r);
      setTask((r.proposal.task as TaskType | null) ?? '');
      setTarget(r.proposal.target ?? '');
      setDropped(r.proposal.drop_columns.map((d) => d.column));
      setApplied(false);
    },
  });

  const needsTarget = task !== '' && !UNSUPERVISED.includes(task);
  const ready = result !== null && task !== '' && (!needsTarget || target !== '');
  const flags = useMemo(
    () =>
      (result?.risk_flags ?? []).map((f) => {
        const code = f.split(':')[0].trim();
        return KNOWN_FLAGS.has(code)
          ? t(`copilot.flags.${code}` as 'copilot.flags.small_sample')
          : t('copilot.flags.other', { flag: code.replace(/_/g, ' ') });
      }),
    [result, t],
  );

  const canAsk = goal.trim().length >= 3 && dataSourceId !== '' && !propose.isPending;

  function apply() {
    if (!result || task === '') return;
    onApply({
      consultationId: result.consultation_id,
      name: result.proposal.pipeline_name,
      task,
      target: needsTarget ? target : '',
      steps: buildSteps(result.proposal, dropped),
      modelSelection: result.proposal.model_selection,
    });
    setApplied(true);
  }

  function discard() {
    if (result) void copilotApi.decide(result.consultation_id, 'rejected').catch(() => undefined);
    setResult(null);
    setApplied(false);
    onDiscard?.();
  }

  const models = result?.proposal.model_selection.models;

  return (
    <section
      className="rounded-xl border border-accent-200 bg-accent-50/50 p-3 dark:border-accent-900/60 dark:bg-accent-950/20"
      data-testid="copilot-box"
    >
      <WithHelp id="studio.copilot">
        <label className="field flex items-center gap-1.5" htmlFor="copilot-goal">
          <Sparkles className="h-3.5 w-3.5 text-accent-600 dark:text-accent-400" aria-hidden />
          {t('copilot.title')}
        </label>
      </WithHelp>
      <textarea
        id="copilot-goal"
        className="input min-h-[64px]"
        value={goal}
        maxLength={GOAL_MAX}
        rows={2}
        onChange={(e) => setGoal(e.target.value)}
        placeholder={t('copilot.placeholder')}
      />
      <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
        <label className="flex items-center gap-2 text-xs text-ink-600 dark:text-ink-300">
          <Checkbox
            checked={includeSample}
            onChange={setIncludeSample}
            aria-label={t('copilot.sample')}
          />
          {t('copilot.sample')}
        </label>
        <Button variant="primary" disabled={!canAsk} onClick={() => propose.mutate()}>
          {propose.isPending ? t('copilot.working') : t('copilot.suggest')}
        </Button>
      </div>
      {!dataSourceId && (
        <p className="mt-2 text-xs text-ink-500 dark:text-ink-400" data-testid="copilot-needs-data">
          {t('copilot.needData')}
        </p>
      )}
      {propose.error && (
        <p className="error mt-2" role="alert">
          {errorMessage(propose.error)}
        </p>
      )}

      {result && (
        <div className="mt-3 space-y-3 border-t border-accent-200 pt-3 dark:border-accent-900/60">
          <div className="flex items-start justify-between gap-2">
            <p className="text-xs font-medium text-ink-700 dark:text-ink-200">
              {result.source === 'llm' ? t('copilot.fromLlm') : t('copilot.fromRules')}
            </p>
            <button
              type="button"
              className="rounded p-0.5 text-ink-400 hover:text-ink-700 dark:hover:text-ink-200"
              aria-label={t('copilot.discard')}
              onClick={discard}
            >
              <X className="h-4 w-4" aria-hidden />
            </button>
          </div>
          {result.note && (
            <p className="text-xs text-ink-500 dark:text-ink-400" data-testid="copilot-note">
              {t(result.note === 'no_llm' ? 'copilot.noteNoLlm' : 'copilot.noteFailed')}
            </p>
          )}
          {result.reasoning_summary && (
            <p className="text-sm text-ink-700 dark:text-ink-200" data-testid="copilot-reasoning">
              {result.reasoning_summary}
            </p>
          )}
          {result.proposal.template && (
            <p className="text-xs text-ink-600 dark:text-ink-300">
              {t('copilot.template', { title: result.proposal.template.title })}
            </p>
          )}

          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="field" htmlFor="copilot-task">
                {t('list.taskLabel')}
              </label>
              <Select
                id="copilot-task"
                value={task}
                onChange={(v) => {
                  setTask(v as TaskType | '');
                  setApplied(false);
                }}
                options={[
                  { value: '', label: t('copilot.pickTask') },
                  ...TASKS.map((v) => ({ value: v, label: t(`list.taskOptions.${v}`) })),
                ]}
              />
            </div>
            {needsTarget && (
              <div>
                <label className="field" htmlFor="copilot-target">
                  {t('management.targetLabel')}
                </label>
                <Select
                  id="copilot-target"
                  value={target}
                  onChange={(v) => {
                    setTarget(v);
                    setApplied(false);
                  }}
                  options={[
                    { value: '', label: t('list.pickColumn') },
                    ...result.columns.map((c) => ({ value: c, label: c })),
                  ]}
                />
              </div>
            )}
          </div>

          <div>
            <p className="field">{t('copilot.dropHeading')}</p>
            {result.proposal.drop_columns.length === 0 ? (
              <p className="text-xs text-ink-500 dark:text-ink-400">{t('copilot.dropNone')}</p>
            ) : (
              <ul className="space-y-1.5" data-testid="copilot-drops">
                {result.proposal.drop_columns.map((d) => {
                  const on = dropped.includes(d.column);
                  return (
                    <li key={d.column} className="flex items-start gap-2 text-xs">
                      <Checkbox
                        checked={on}
                        aria-label={t('copilot.dropAria', { column: d.column })}
                        onChange={(v) => {
                          setDropped(
                            v ? [...dropped, d.column] : dropped.filter((c) => c !== d.column),
                          );
                          setApplied(false);
                        }}
                        className="mt-0.5"
                      />
                      <span className="min-w-0">
                        <span className="break-all font-mono text-ink-900 dark:text-ink-50">
                          {d.column}
                        </span>
                        <span className="block text-ink-500 dark:text-ink-400">
                          {d.reason_code
                            ? t(`copilot.reasons.${d.reason_code}` as 'copilot.reasons.id_like')
                            : d.reason}
                        </span>
                      </span>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>

          {Array.isArray(models) && models.length > 0 && (
            <p className="text-xs text-ink-600 dark:text-ink-300">
              {t('copilot.models', {
                list: (models as Array<{ id: string }>).map((m) => m.id).join(', '),
              })}
            </p>
          )}

          {flags.length > 0 && (
            <ul className="space-y-1" data-testid="copilot-flags">
              {flags.map((f) => (
                <li
                  key={f}
                  className="flex items-start gap-1.5 text-xs text-amber-700 dark:text-amber-300"
                >
                  <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />
                  {f}
                </li>
              ))}
            </ul>
          )}

          <div className="flex flex-wrap items-center justify-end gap-2">
            {applied && (
              <span className="mr-auto text-xs text-emerald-700 dark:text-emerald-300" role="status">
                {t('copilot.applied')}
              </span>
            )}
            <Button onClick={discard}>{t('copilot.discard')}</Button>
            <Button variant="primary" disabled={!ready} onClick={apply}>
              {t('copilot.use')}
            </Button>
          </div>
        </div>
      )}
    </section>
  );
}
