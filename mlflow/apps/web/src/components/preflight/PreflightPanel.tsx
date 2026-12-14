/**
 * The check that runs on the real data before training: every problem in plain
 * words, how bad it is, and a button that solves it. Mounted on the review
 * stage; it also feeds the notes next to each algorithm and tells the Train
 * button when something would be refused (`preflightStore`).
 */
import { useEffect } from 'react';
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { CircleAlert, CircleCheck, Info, TriangleAlert } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { pipelineSpecsApi } from '@/api/endpoints';
import { errorMessage } from '@/api/errors';
import { preflightApi, type PreflightFix, type PreflightIssue } from '@/api/preflight';
import type { ModelSelection, PipelineSpecStep, TaskType } from '@/api/types';
import type { StageKey } from '@/components/stageBar.helpers';
import { Button } from '@/components/ui/Button';
import { issueText } from './issueText';
import { applyFix, NAVIGATION_FIXES } from './preflightFixes';
import { usePreflightStore } from './preflightStore';

export interface PreflightPanelProps {
  specId: string;
  projectId: string;
  dataSourceId: string | null | undefined;
  /** Name, dataset and target of the pipeline: a task switch makes a copy of it. */
  name: string;
  datasetId: string | null | undefined;
  target: string | null;
  steps: PipelineSpecStep[];
  selection: ModelSelection;
  newStepId: () => string;
  modelName: (id: string) => string;
  /** The person may look but not change the pipeline. */
  readOnly?: boolean;
  /** Feed the Models step without showing anything (other stages). */
  silent?: boolean;
  onSteps: (next: PipelineSpecStep[]) => void;
  onSelection: (next: ModelSelection) => void;
  onGo: (stage: StageKey) => void;
  onOpenStep: (stepId: string) => void;
  /** A pipeline was created (another task): open it. */
  onCreated: (specId: string) => void;
}

/** Model problems shown before "show all". */
const FOLDED = 6;

export function PreflightPanel(props: PreflightPanelProps) {
  const { specId, dataSourceId, steps, selection, silent } = props;
  const { t } = useTranslation('errors');
  const qc = useQueryClient();
  const set = usePreflightStore((s) => s.set);
  const clear = usePreflightStore((s) => s.clear);

  const check = useQuery({
    queryKey: ['pipeline-specs', specId, 'preflight', dataSourceId, steps, selection],
    queryFn: () =>
      preflightApi.run(specId, {
        data_source_id: dataSourceId,
        steps,
        model_selection: selection,
        suitability: true,
      }),
    enabled: !!dataSourceId,
    staleTime: 60_000,
    retry: false,
    placeholderData: keepPreviousData,
  });

  const data = check.data;
  useEffect(() => {
    if (data?.status === 'ok') {
      set({
        suitability: data.suitability,
        // While re-checking an edit, the old verdict must not hold the button.
        blocks: check.isPlaceholderData
          ? 0
          : data.issues.filter((i) => i.severity === 'block').length,
      });
    }
  }, [data, check.isPlaceholderData, set]);
  useEffect(() => clear, [clear, specId]);

  const switchTask = useMutation({
    mutationFn: (task: string) =>
      pipelineSpecsApi.create(props.projectId, {
        name: `${props.name} (${t(`preflight.tasks.${task}` as 'preflight.tasks.regression')})`,
        task: task as TaskType,
        target_column: props.target ?? undefined,
        dataset_id: props.datasetId ?? undefined,
        steps,
        model_selection: {} as ModelSelection,
      }),
    onSuccess: (spec) => {
      void qc.invalidateQueries({ queryKey: ['pipeline-specs'] });
      props.onCreated(spec.id);
    },
  });

  if (silent || !dataSourceId) return null;

  function run(fix: PreflightFix) {
    const result = applyFix(fix, { steps, selection, newStepId: props.newStepId });
    if (!result) return;
    if (result.steps) props.onSteps(result.steps);
    if (result.selection) props.onSelection(result.selection);
    if (result.openStep) props.onOpenStep(result.openStep);
    if (result.go) props.onGo(result.go);
    if (result.switchTask) switchTask.mutate(result.switchTask);
  }

  if (check.isPending) {
    return (
      <p role="status" className="mt-3 text-[13px] text-ink-600 dark:text-ink-300">
        {t('preflight.checking')}
      </p>
    );
  }
  if (check.isError) {
    return (
      <div
        role="status"
        className="mt-3 flex flex-wrap items-center gap-2 text-[13px] text-ink-600 dark:text-ink-300"
      >
        <span>{t('preflight.failed', { reason: errorMessage(check.error) })}</span>
        <Button className="!py-1 !text-[12.5px]" onClick={() => void check.refetch()}>
          {t('preflight.retry')}
        </Button>
      </div>
    );
  }
  if (!data || data.status !== 'ok') return null;

  const of = (severity: PreflightIssue['severity']) =>
    data.issues.filter((i) => i.severity === severity);
  const groups = [
    { key: 'block', issues: of('block'), Icon: CircleAlert, tone: 'text-danger-700 dark:text-danger-300' },
    { key: 'model', issues: of('model'), Icon: TriangleAlert, tone: 'text-warn-700 dark:text-warn-400' },
    { key: 'warning', issues: of('warning'), Icon: Info, tone: 'text-ink-700 dark:text-ink-200' },
  ] as const;

  if (data.issues.length === 0) {
    return (
      <p
        role="status"
        className="mt-3 flex items-center gap-2 text-[13px] font-medium text-success-800 dark:text-success-300"
      >
        <CircleCheck size={15} aria-hidden />
        {t('preflight.clean', { count: data.rows ?? 0 })}
      </p>
    );
  }

  return (
    <section
      aria-label={t('preflight.title')}
      aria-busy={check.isFetching}
      className="mt-3 rounded-[12px] border border-[#ececef] bg-white px-4 py-3 dark:border-ink-800 dark:bg-ink-900"
    >
      <h3 className="text-[14px] font-semibold text-ink-900 dark:text-ink-50">
        {t('preflight.title')}
      </h3>
      <p className="mt-0.5 text-[12.5px] text-ink-500 dark:text-ink-400">{t('preflight.lead')}</p>
      {groups.map(
        ({ key, issues, Icon, tone }) =>
          issues.length > 0 && (
            <div key={key} role={key === 'block' ? 'alert' : undefined} className="mt-3">
              <h4 className={`flex items-center gap-1.5 text-[13px] font-semibold ${tone}`}>
                <Icon size={14} aria-hidden />
                {t(`preflight.groups.${key}` as 'preflight.groups.block', { count: issues.length })}
              </h4>
              <IssueList
                issues={issues}
                modelName={props.modelName}
                readOnly={props.readOnly || switchTask.isPending}
                onFix={run}
              />
            </div>
          ),
      )}
      {switchTask.error && (
        <p role="alert" className="error mt-3 !text-[13px]">
          {errorMessage(switchTask.error)}
        </p>
      )}
    </section>
  );
}

function IssueList({
  issues,
  modelName,
  readOnly,
  onFix,
}: {
  issues: PreflightIssue[];
  modelName: (id: string) => string;
  readOnly?: boolean;
  onFix: (fix: PreflightFix) => void;
}) {
  const { t } = useTranslation('errors');
  const row = (issue: PreflightIssue, i: number) => {
    const known = issue.fixes.filter(
      (f) => applyFix(f, { steps: [], selection: {} as ModelSelection, newStepId: () => '' }) !== null,
    );
    const fixes = known.filter((f) => !readOnly || NAVIGATION_FIXES.has(f.action));
    return (
      <li
        key={`${issue.code}-${issue.model_id ?? issue.step_id ?? ''}-${i}`}
        className="flex flex-wrap items-center gap-x-3 gap-y-1.5 py-1.5"
      >
        <p className="min-w-0 flex-1 basis-64 text-[13px] text-ink-800 dark:text-ink-100">
          {issue.model_id && <span className="font-semibold">{modelName(issue.model_id)}: </span>}
          {issueText(issue)}
        </p>
        <span className="flex flex-wrap gap-1.5">
          {fixes.map((f, k) => {
            const label = fixLabel(f, t as unknown as FixT);
            return (
              <Button
                key={k}
                className="!px-2.5 !py-1 !text-[12.5px]"
                onClick={() => onFix(f)}
              >
                {label}
              </Button>
            );
          })}
        </span>
      </li>
    );
  };
  return (
    <>
      <ul className="mt-1 divide-y divide-ink-100 dark:divide-ink-800">
        {issues.slice(0, FOLDED).map(row)}
      </ul>
      {issues.length > FOLDED && (
        <details className="mt-1">
          <summary className="cursor-pointer text-[12.5px] font-medium text-accent-700 dark:text-accent-300">
            {t('preflight.more', { count: issues.length - FOLDED })}
          </summary>
          <ul className="divide-y divide-ink-100 dark:divide-ink-800">
            {issues.slice(FOLDED).map((x, i) => row(x, i + FOLDED))}
          </ul>
        </details>
      )}
    </>
  );
}

type FixT = (key: string, options?: Record<string, unknown>) => string;

/** The button text of a fix, in plain words. */
function fixLabel(fix: PreflightFix, t: FixT): string {
  if (fix.action === 'set_param') {
    const param = String(fix.params.param ?? '');
    const specific = `preflight.setParam.${param}`;
    // `t` returns the key itself when it has no text.
    const known = t(specific, { value: fix.params.value });
    if (known !== specific) return known;
    // Without a plain phrase: the parameter in words, never the raw key.
    const name = t(`preflight.paramNames.${param}`, { defaultValue: param.replace(/_/g, ' ') });
    return t('preflight.fixes.set_param', { param: name, value: fix.params.value });
  }
  return t(`preflight.fixes.${fix.action}`, fixParams(fix, t as unknown as (key: string) => string));
}

/** Interpolation values of a fix label: lists joined, choices in words. */
function fixParams(fix: PreflightFix, t: (key: string) => string): Record<string, unknown> {
  const out: Record<string, unknown> = { ...fix.params };
  if (Array.isArray(fix.params.columns)) {
    out.columns = fix.params.columns.slice(0, 2).join(', ');
    out.count = fix.params.columns.length;
  }
  if (Array.isArray(fix.params.classes)) out.classes = fix.params.classes.join(', ');
  if (typeof fix.params.rows === 'number') out.count = fix.params.rows;
  if (typeof fix.params.rule === 'string') out.rule = t(`preflight.rules.${fix.params.rule}`);
  if (typeof fix.params.task === 'string') out.task = t(`preflight.tasks.${fix.params.task}`);
  return out;
}
