/**
 * "Suggest new columns" on the Columns step of the Pipeline Studio.
 *
 * Starts a background search (`POST /projects/{id}/autofe-jobs`), follows it,
 * shows each proposed column with its measured gain and a plain explanation,
 * and appends the ticked ones to the editor as ordinary pipeline steps
 * (`POST /autofe-jobs/{id}/keep`). Nothing is saved here: the Studio saves
 * with its own Save, so undo and versions behave as usual.
 */

import { useEffect, useId, useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ChevronDown, ChevronRight, Loader2, Sparkles, Square } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { autofeApi } from '@/api/endpoints';
import { errorMessage, localizeCode } from '@/api/errors';
import type { AutoFeCandidateResult, AutoFeJob, PipelineSpecStep } from '@/api/types';
import { AdvancedSection } from '@/components/ui/AdvancedSection';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Checkbox } from '@/components/ui/Checkbox';
import { HelpTip } from '@/components/ui/HelpTip';
import {
  TONE,
  canKeep,
  explanationValues,
  formatGain,
  formatScore,
  helpfulIds,
  isActive,
  latestFor,
  onnxBlocked,
  progressPercent,
} from './AutoFeaturePanel.helpers';

export interface AutoFeaturePanelProps {
  projectId: string;
  dataSourceId: string | null;
  target: string | null;
  task: string | null;
  /** The pipeline as it is now: part of the baseline the gains are measured against. */
  steps: PipelineSpecStep[];
  /** Append the kept steps to the editor. */
  onKeep: (kept: PipelineSpecStep[], newColumns: string[]) => void;
  /** Read-only roles and demo accounts: shows results, starts nothing. */
  readOnly?: boolean;
  disabled?: boolean;
  className?: string;
}

export function AutoFeaturePanel({
  projectId,
  dataSourceId,
  target,
  task,
  steps,
  onKeep,
  readOnly,
  disabled,
  className = '',
}: AutoFeaturePanelProps) {
  const { t } = useTranslation('studio');
  const tx = t as unknown as (key: string, o?: Record<string, unknown>) => string;
  const bodyId = useId();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [jobId, setJobId] = useState<string | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [rows, setRows] = useState('');
  const [count, setCount] = useState('');
  const [seconds, setSeconds] = useState('');

  const limits = useQuery({
    queryKey: ['autofe', 'limits'],
    queryFn: autofeApi.limits,
    enabled: open,
    staleTime: 10 * 60 * 1000,
  });
  const recent = useQuery({
    queryKey: ['autofe', projectId, 'jobs'],
    queryFn: () => autofeApi.list(projectId),
    enabled: open && jobId === null,
  });
  useEffect(() => {
    if (jobId === null) {
      const last = latestFor(recent.data, dataSourceId, target);
      if (last) setJobId(last.id);
    }
  }, [recent.data, jobId, dataSourceId, target]);

  const job = useQuery({
    queryKey: ['autofe', 'job', jobId],
    queryFn: () => autofeApi.get(jobId!),
    enabled: !!jobId,
    refetchInterval: (q) => (isActive(q.state.data) ? 1500 : false),
  });
  const data: AutoFeJob | undefined = job.data;
  const result = data?.status === 'succeeded' ? (data.result ?? null) : null;

  // The ticked set starts as the candidates that help, whenever a new result arrives.
  const resultKey = result ? `${data?.id}:${result.candidates.length}` : '';
  useEffect(() => {
    setSelected(new Set(helpfulIds(result)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [resultKey]);

  const start = useMutation({
    mutationFn: () =>
      autofeApi.start(projectId, {
        data_source_id: dataSourceId!,
        target: target!,
        task,
        existing_steps: steps,
        ...(rows ? { sample_rows: Number(rows) } : {}),
        ...(count ? { max_candidates: Number(count) } : {}),
        ...(seconds ? { time_budget_seconds: Number(seconds) } : {}),
      }),
    onSuccess: (created) => {
      setJobId(created.id);
      queryClient.setQueryData(['autofe', 'job', created.id], created);
    },
  });
  const cancel = useMutation({
    mutationFn: () => autofeApi.cancel(jobId!),
    onSuccess: (done) => queryClient.setQueryData(['autofe', 'job', done.id], done),
  });
  const keep = useMutation({
    mutationFn: () => autofeApi.keep(jobId!, [...selected], steps),
    onSuccess: (kept) => onKeep(kept.steps, kept.new_columns),
  });

  const lim = limits.data?.limits;
  const active = isActive(data) || start.isPending;
  const canStart = !readOnly && !disabled && !!dataSourceId && !!target && !active;
  const blocked = useMemo(() => onnxBlocked(result, selected), [result, selected]);

  const toggle = (id: string, on: boolean) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (on) next.add(id);
      else next.delete(id);
      return next;
    });

  const metric = result ? tx(`autofe.metric.${result.metric}`) : '';

  const header = (
    <>
      <button
        type="button"
        aria-expanded={open}
        aria-controls={bodyId}
        onClick={() => setOpen((o) => !o)}
        className="flex min-w-0 flex-1 items-center gap-2 rounded-md text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500"
      >
        {open ? (
          <ChevronDown className="h-4 w-4 shrink-0 text-ink-500 dark:text-ink-400" aria-hidden />
        ) : (
          <ChevronRight className="h-4 w-4 shrink-0 text-ink-500 dark:text-ink-400" aria-hidden />
        )}
        <Sparkles className="h-4 w-4 shrink-0 text-accent-600 dark:text-accent-400" aria-hidden />
        <span>{t('autofe.title')}</span>
      </button>
      <HelpTip id="studio.autofe" />
    </>
  );

  return (
    <Card header={header} className={`${className} ${open ? '' : '[&>[data-slot=body]]:hidden'}`}>
      <div data-testid="autofe-panel" id={bodyId} hidden={!open} className="space-y-3">
        <p className="text-[13px] text-ink-600 dark:text-ink-300">{t('autofe.lead')}</p>

        {!target && <p className="text-sm text-ink-500 dark:text-ink-400">{t('autofe.noTarget')}</p>}
        {readOnly && (
          <p role="note" className="text-sm text-ink-500 dark:text-ink-400">
            {t('autofe.readOnly')}
          </p>
        )}

        {!readOnly && (
          <AdvancedSection formId="autofe-limits" hint={t('autofe.limitsHint')}>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
              <LimitField
                label={t('autofe.rows')}
                value={rows}
                onChange={setRows}
                placeholder={lim ? String(lim.sample_rows) : ''}
                max={lim?.max_sample_rows}
                min={lim?.min_rows}
              />
              <LimitField
                label={t('autofe.candidates')}
                value={count}
                onChange={setCount}
                placeholder={lim ? String(lim.max_candidates) : ''}
                max={lim?.max_candidates_hard}
                min={1}
              />
              <LimitField
                label={t('autofe.seconds')}
                value={seconds}
                onChange={setSeconds}
                placeholder={lim ? String(lim.time_budget_seconds) : ''}
                max={lim?.max_time_budget_seconds}
                min={5}
              />
            </div>
          </AdvancedSection>
        )}

        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="primary"
            icon={active ? Loader2 : Sparkles}
            disabled={!canStart}
            onClick={() => start.mutate()}
          >
            {active ? t('autofe.looking') : data ? t('autofe.lookAgain') : t('autofe.look')}
          </Button>
          {isActive(data) && !readOnly && (
            <Button icon={Square} onClick={() => cancel.mutate()} disabled={cancel.isPending}>
              {t('autofe.stop')}
            </Button>
          )}
        </div>

        {start.error && (
          <p role="alert" className="error">
            {errorMessage(start.error)}
          </p>
        )}
        {job.error && (
          <p role="alert" className="error">
            {errorMessage(job.error)}
          </p>
        )}

        {isActive(data) && data && (
          <div role="status" aria-live="polite" className="space-y-1">
            <div
              className="h-1.5 overflow-hidden rounded-full bg-ink-100 dark:bg-ink-800"
              role="progressbar"
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={progressPercent(data.progress)}
              aria-label={t('autofe.progressAria')}
            >
              <div
                className="h-full rounded-full bg-accent-600 transition-all"
                style={{ width: `${progressPercent(data.progress)}%` }}
              />
            </div>
            <p className="text-[12px] text-ink-500 dark:text-ink-400">
              {tx(`autofe.phase.${data.progress.phase}`, {
                defaultValue: t('autofe.phase.candidates'),
                done: data.progress.done,
                total: data.progress.total,
              })}
            </p>
          </div>
        )}

        {data?.status === 'failed' && (
          <p role="alert" className="error">
            {localizeCode(data.error?.code, data.error?.params, data.error?.message) ??
              t('autofe.failed')}
          </p>
        )}
        {data?.status === 'cancelled' && (
          <p role="status" className="text-sm text-ink-500 dark:text-ink-400">
            {t('autofe.cancelled')}
          </p>
        )}

        {result && (
          <div className="space-y-3">
            <p className="flex flex-wrap items-center gap-1 text-[13px] text-ink-700 dark:text-ink-200">
              {t('autofe.baseline', { score: formatScore(result.baseline_score), metric })}
              <HelpTip id="studio.autofeGain" />
            </p>
            <p className="text-[12px] text-ink-500 dark:text-ink-400">
              {t('autofe.measuredOn', { rows: result.rows_used, total: result.rows_total })}
              {result.stopped_early ? ` ${t('autofe.stoppedEarly')}` : ''}
            </p>
            {result.candidates.length === 0 ? (
              <p className="text-sm text-ink-500 dark:text-ink-400">{t('autofe.none')}</p>
            ) : (
              <ul className="space-y-2" data-testid="autofe-candidates">
                {result.candidates.map((c) => (
                  <CandidateRow
                    key={c.candidate.id}
                    c={c}
                    baseline={result.baseline_score}
                    checked={selected.has(c.candidate.id)}
                    disabled={!!readOnly || !!disabled}
                    onToggle={(on) => toggle(c.candidate.id, on)}
                  />
                ))}
              </ul>
            )}
            {result.combined_gain !== null && result.combined_ids.length > 1 && (
              <p className="text-[13px] text-ink-700 dark:text-ink-200">
                {t('autofe.combined', {
                  count: result.combined_ids.length,
                  gain: formatGain(result.combined_gain),
                })}
              </p>
            )}
            {blocked.length > 0 && (
              <p role="note" className="flex items-center gap-1 text-[12.5px] text-warning-800 dark:text-warning-300">
                {t('autofe.onnxWarning', { count: blocked.length })}
                <HelpTip id="studio.autofeOnnx" />
              </p>
            )}
            {!readOnly && (
              <div className="flex flex-wrap items-center gap-2">
                <Button
                  variant="primary"
                  disabled={selected.size === 0 || keep.isPending || !!disabled}
                  onClick={() => keep.mutate()}
                >
                  {t('autofe.keep', { count: selected.size })}
                </Button>
                {keep.error && (
                  <span role="alert" className="error">
                    {errorMessage(keep.error)}
                  </span>
                )}
              </div>
            )}
          </div>
        )}
      </div>
    </Card>
  );
}

function LimitField({
  label,
  value,
  onChange,
  placeholder,
  min,
  max,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  placeholder: string;
  min?: number;
  max?: number;
}) {
  const id = useId();
  return (
    <label htmlFor={id} className="block text-[12.5px] text-ink-600 dark:text-ink-300">
      {label}
      <input
        id={id}
        type="number"
        inputMode="numeric"
        className="input mt-0.5 w-full"
        value={value}
        placeholder={placeholder}
        min={min}
        max={max}
        onChange={(e) => onChange(e.target.value)}
      />
    </label>
  );
}

function CandidateRow({
  c,
  baseline,
  checked,
  disabled,
  onToggle,
}: {
  c: AutoFeCandidateResult;
  baseline: number;
  checked: boolean;
  disabled: boolean;
  onToggle: (on: boolean) => void;
}) {
  const { t } = useTranslation('studio');
  const tx = t as unknown as (key: string, o?: Record<string, unknown>) => string;
  const id = useId();
  const title = tx(`autofe.kind.${c.candidate.kind}`, {
    defaultValue: c.candidate.kind,
    ...c.candidate.params,
  });
  const text =
    c.explanation_code === 'failed' || c.explanation_code === 'skipped_budget'
      ? tx(`autofe.explain.${c.explanation_code}`)
      : tx(`autofe.explain.${c.explanation_code}`, {
          defaultValue: c.explanation,
          ...explanationValues(c, baseline),
        });
  return (
    <li className="rounded-[10px] border border-ink-200 p-2.5 dark:border-ink-800">
      <div className="flex items-start gap-2">
        <Checkbox
          checked={checked}
          disabled={disabled || !canKeep(c)}
          onChange={onToggle}
          aria-label={t('autofe.keepOne', { title })}
          aria-describedby={id}
        />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span className="text-sm font-medium text-ink-900 dark:text-ink-50">{title}</span>
            <span className={`${TONE[c.status]} text-[10.5px]`}>
              {tx(`autofe.verdict.${c.status}`)}
            </span>
            {c.gain !== null && (
              <span
                className="font-mono text-[12px] text-ink-700 dark:text-ink-200"
                data-testid="autofe-gain"
              >
                {formatGain(c.gain)}
              </span>
            )}
          </div>
          <p id={id} className="mt-0.5 text-[12.5px] text-ink-600 dark:text-ink-300">
            {text}
          </p>
          <p className="mt-0.5 flex items-start gap-1 text-[12px] text-ink-500 dark:text-ink-400">
            <span>
              {tx(`autofe.why.${c.candidate.kind}`, { defaultValue: c.candidate.why ?? '' })}
            </span>
            <HelpTip id="studio.autofeWhy" />
          </p>
          <p className="mt-0.5 break-words font-mono text-[11px] text-ink-500 dark:text-ink-400">
            {c.candidate.new_columns.join(', ')}
          </p>
          {!c.candidate.onnx_supported && (
            <p className="mt-0.5 text-[11.5px] text-ink-500 dark:text-ink-400">
              {t('autofe.notOnnx')}
            </p>
          )}
        </div>
      </div>
    </li>
  );
}
