/**
 * Models stage extras: neural networks, custom metrics and your own estimators.
 * Each choice is stored on the pipeline's model selection (`neural`,
 * `custom_metrics`, `custom_estimators`) and reaches the run as plan options.
 * Your own code (an estimator, a Python metric) runs only on a compute agent,
 * which is picked when training starts; the note here says so up front.
 */
import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { modelBreadthApi } from '@/api/modelBreadth';
import type { ModelSelection, TaskType } from '@/api/types';
import { Card } from '@/components/ui/Card';
import { Checkbox } from '@/components/ui/Checkbox';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';

/** The tasks the neural networks, custom metrics and own estimators apply to. */
// eslint-disable-next-line react-refresh/only-export-components -- shared helper, same practice as the rest of the app
export function breadthApplies(task: TaskType): boolean {
  return task === 'classification' || task === 'regression';
}

function without(selection: ModelSelection, key: 'neural' | 'custom_metrics' | 'custom_estimators'): ModelSelection {
  const next = { ...selection };
  delete next[key];
  return next;
}

/** Selection with `key` set to `value`, or removed when empty / false. */
// eslint-disable-next-line react-refresh/only-export-components -- shared helper, same practice as the rest of the app
export function withBreadth(
  selection: ModelSelection,
  key: 'neural' | 'custom_metrics' | 'custom_estimators',
  value: boolean | string[],
): ModelSelection {
  const empty = value === false || (Array.isArray(value) && value.length === 0);
  return empty ? without(selection, key) : { ...selection, [key]: value };
}

function ids(selection: ModelSelection, key: 'custom_metrics' | 'custom_estimators'): string[] {
  const v = selection[key];
  return Array.isArray(v) ? v.filter((x): x is string => typeof x === 'string') : [];
}

export interface AlgorithmBreadthOptionsProps {
  task: TaskType;
  workspaceId: string | null | undefined;
  selection: ModelSelection;
  onChange: (next: ModelSelection) => void;
  disabled?: boolean;
}

function Row({ checked, onChange, label, disabled, note }: { checked: boolean; onChange: (v: boolean) => void; label: string; disabled?: boolean; note?: string }) {
  return (
    <div className="flex items-start gap-2 text-sm">
      <Checkbox checked={checked} onChange={onChange} aria-label={label} disabled={disabled} className="mt-0.5" />
      <span>
        {label}
        {note ? <span className="block text-xs text-ink-500 dark:text-ink-400">{note}</span> : null}
      </span>
    </div>
  );
}

/** Renders nothing (and asks for nothing) for tasks it does not apply to or without a workspace. */
export function AlgorithmBreadthOptions(props: AlgorithmBreadthOptionsProps) {
  if (!props.workspaceId || !breadthApplies(props.task)) return null;
  return <BreadthCard {...props} workspaceId={props.workspaceId} />;
}

function BreadthCard({ task, workspaceId, selection, onChange, disabled }: AlgorithmBreadthOptionsProps & { workspaceId: string }) {
  const { t } = useTranslation('experiments');
  const ws = workspaceId;
  const enabled = true;
  const neural = useQuery({ queryKey: ['neural', ws], queryFn: () => modelBreadthApi.neural(ws), enabled, retry: false });
  const metrics = useQuery({ queryKey: ['model-metrics', ws], queryFn: () => modelBreadthApi.metrics(ws), enabled, retry: false });
  const estimators = useQuery({ queryKey: ['custom-estimators', ws], queryFn: () => modelBreadthApi.estimators(ws), enabled, retry: false });
  const pickedMetrics = ids(selection, 'custom_metrics');
  const pickedEstimators = ids(selection, 'custom_estimators');
  const myMetrics = (metrics.data ?? []).filter((m) => m.task === 'any' || m.task === task);
  const myEstimators = (estimators.data ?? []).filter((e) => e.task === task);
  const toggle = (list: string[], id: string) => (list.includes(id) ? list.filter((x) => x !== id) : [...list, id]);
  const needsAgent =
    pickedEstimators.length > 0 || myMetrics.some((m) => pickedMetrics.includes(m.id) && m.kind === 'python');
  const neuralOn = selection.neural === true;

  return (
    <Card
      className="mb-4"
      header={<WithHelp id="runs.moreModels">{t('algorithms.breadth.title')}</WithHelp>}
    >
      <div className="space-y-4" data-testid="algorithm-breadth">
        <p className="text-[13px] text-ink-600 dark:text-ink-300">{t('algorithms.breadth.lead')}</p>

        <div>
          <div className="flex items-center gap-1.5">
            <Row
              checked={neuralOn && !!neural.data?.available}
              onChange={(v) => onChange(withBreadth(selection, 'neural', v))}
              label={t('algorithms.breadth.neural')}
              disabled={disabled || !neural.data?.available}
            />
            <HelpTip id="runs.neural" />
          </div>
          {neural.data && !neural.data.available ? (
            <p className="mt-1 pl-6 text-xs text-ink-500 dark:text-ink-400">
              {t('algorithms.breadth.neuralAbsent')}
              {neural.data.install_hint ? <span data-i18n-ignore>{` ${neural.data.install_hint}`}</span> : null}
            </p>
          ) : null}
          {neural.data?.available && !neural.data.gpu_image ? (
            <p className="mt-1 pl-6 text-xs text-ink-500 dark:text-ink-400">{t('algorithms.breadth.neuralCpu')}</p>
          ) : null}
        </div>

        <div>
          <p className="flex items-center gap-1 text-sm font-medium">
            {t('algorithms.breadth.metrics')} <HelpTip id="runs.customMetric" />
          </p>
          {myMetrics.length === 0 ? (
            <p className="mt-1 text-xs text-ink-500 dark:text-ink-400">
              {t('algorithms.breadth.noMetrics')}{' '}
              <Link className="text-accent-700 hover:underline dark:text-accent-300" to={`/workspaces/${ws}/model-extensions`}>
                {t('algorithms.breadth.define')}
              </Link>
            </p>
          ) : (
            <div className="mt-1 space-y-1.5">
              {myMetrics.map((m) => (
                <Row
                  key={m.id}
                  checked={pickedMetrics.includes(m.id)}
                  onChange={() => onChange(withBreadth(selection, 'custom_metrics', toggle(pickedMetrics, m.id)))}
                  label={m.name}
                  disabled={disabled}
                  note={m.kind === 'python' ? t('algorithms.breadth.pythonMetric') : undefined}
                />
              ))}
            </div>
          )}
        </div>

        <div>
          <p className="flex items-center gap-1 text-sm font-medium">
            {t('algorithms.breadth.estimators')} <HelpTip id="runs.ownEstimator" />
          </p>
          {myEstimators.length === 0 ? (
            <p className="mt-1 text-xs text-ink-500 dark:text-ink-400">
              {t('algorithms.breadth.noEstimators')}{' '}
              <Link className="text-accent-700 hover:underline dark:text-accent-300" to={`/workspaces/${ws}/model-extensions`}>
                {t('algorithms.breadth.define')}
              </Link>
            </p>
          ) : (
            <div className="mt-1 space-y-1.5">
              {myEstimators.map((e) => (
                <Row
                  key={e.id}
                  checked={pickedEstimators.includes(e.id)}
                  onChange={() => onChange(withBreadth(selection, 'custom_estimators', toggle(pickedEstimators, e.id)))}
                  label={e.display_name ?? e.name}
                  disabled={disabled}
                />
              ))}
            </div>
          )}
        </div>

        {needsAgent ? (
          <p role="note" className="rounded-lg border border-warn-200 bg-warn-50 px-3 py-2 text-[13px] text-warn-800 dark:border-warn-900 dark:bg-warn-950/30 dark:text-warn-200">
            {t('algorithms.breadth.needsAgent')}
          </p>
        ) : null}
      </div>
    </Card>
  );
}
