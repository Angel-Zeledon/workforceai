/**
 * Model monitoring of a deployment (Deployment > Monitor): how the model's
 * answers, inputs, data quality and results change window by window, with
 * alert rules, your own metrics and the real answers that make results
 * measurable.
 *
 * Contract: services/api/pycaret_server/api/model_monitor.py
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Activity, Play, Save } from 'lucide-react';
import { useEffect, useId, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/errors';
import { deploymentsApi } from '@/api/endpoints';
import { modelMonitorApi, type Granularity, type MonitorConfig } from '@/api/modelMonitor';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Checkbox } from '@/components/ui/Checkbox';
import { HelpTip } from '@/components/ui/HelpTip';
import { SegmentedControl } from '@/components/ui/SegmentedControl';
import { Switch } from '@/components/ui/Switch';
import { formatDateTime, formatNumber } from '@/i18n/format';
import { CustomMetricEditor } from './CustomMetricEditor';
import { GroundTruthCard } from './GroundTruthCard';
import { MonitorAlerts } from './MonitorAlerts';
import { MonitorDashboard } from './MonitorDashboard';
import { RuleEditor } from './RuleEditor';
import {
  DEFAULT_LOOKBACK,
  GRANULARITIES,
  MAX_EMBED_COLUMNS,
  fromLocalInput,
  sameConfig,
  toBody,
  toLocalInput,
} from './modelMonitor.helpers';

export interface ModelMonitorPanelProps {
  deploymentId: string;
  /** Can acknowledge alerts and run a check (not a viewer). */
  canWrite: boolean;
  /** Can change the settings (workspace admin). */
  canAdmin: boolean;
}

const key = (id: string, ...rest: unknown[]) => ['model-monitor', id, ...rest];
const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, Number.isFinite(v) ? v : lo));

export function ModelMonitorPanel({ deploymentId, canWrite, canAdmin }: ModelMonitorPanelProps) {
  const { t } = useTranslation('modelmonitor');
  const qc = useQueryClient();
  const state = useQuery({ queryKey: key(deploymentId, 'state'), queryFn: () => modelMonitorApi.get(deploymentId) });
  const endpoint = useQuery({
    queryKey: ['deployments', deploymentId, 'endpoint'],
    queryFn: () => deploymentsApi.endpoint(deploymentId),
    staleTime: 5 * 60_000,
  });
  const [draft, setDraft] = useState<MonitorConfig | null>(null);
  useEffect(() => {
    if (state.data) setDraft(state.data.config);
  }, [state.data]);

  const gran = state.data?.config.granularity ?? 'day';
  const lookback = state.data?.config.lookback_windows ?? DEFAULT_LOOKBACK[gran];
  const windows = useQuery({
    queryKey: key(deploymentId, 'windows', gran, lookback),
    queryFn: () => modelMonitorApi.windows(deploymentId, { granularity: gran, limit: Math.min(200, lookback) }),
    enabled: !!state.data,
    refetchInterval: 60_000,
  });

  const save = useMutation({
    mutationFn: (cfg: MonitorConfig) => modelMonitorApi.save(deploymentId, toBody(cfg)),
    onSuccess: (data) => {
      qc.setQueryData(key(deploymentId, 'state'), data);
      void qc.invalidateQueries({ queryKey: key(deploymentId, 'windows') });
    },
  });
  const run = useMutation({
    mutationFn: () => modelMonitorApi.run(deploymentId),
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: key(deploymentId) });
    },
  });

  if (state.isPending) {
    return (
      <Card>
        <p role="status" className="text-[13px] text-ink-500 dark:text-ink-400">
          {t('loading')}
        </p>
      </Card>
    );
  }
  if (state.isError) {
    return (
      <Card>
        <p role="alert" className="text-[13px] text-danger-600 dark:text-danger-400">
          {errorMessage(state.error)}
        </p>
      </Card>
    );
  }
  const s = state.data;
  const cfg = draft ?? s.config;
  const dirty = !sameConfig(cfg, s.config);
  const update = (patch: Partial<MonitorConfig>) => setDraft({ ...cfg, ...patch });
  const columns = (endpoint.data?.columns ?? []).map((c) => c.name);
  const customNames = s.config.custom_metrics.map((m) => m.name);
  const canEdit = canAdmin;
  const saveBar = (
    <SaveBar dirty={dirty} canSave={canEdit} pending={save.isPending} error={save.error} onSave={() => save.mutate(cfg)} />
  );

  return (
    <div className="space-y-5" data-testid="model-monitor">
      <Card
        header={
          <>
            <Activity className="h-4 w-4 shrink-0 text-ink-500" aria-hidden />
            <span className="flex items-center gap-1">
              {t('title')}
              <HelpTip id="deploy.modelMonitor" />
            </span>
            <span className="ml-auto flex flex-wrap items-center gap-3 font-normal">
              <div className="flex items-center gap-1">
                <label className="flex items-center gap-2 text-[13px] text-ink-700 dark:text-ink-200">
                {t('enabled')}
                <Switch checked={cfg.enabled} disabled={!canEdit} aria-label={t('enabled')} onChange={(v) => update({ enabled: v })} />
              </label>
                <HelpTip id="deploy.modelMonitor" />
              </div>
              <Button icon={Play} disabled={!canWrite || !s.configured || run.isPending} onClick={() => run.mutate()}>
                {run.isPending ? t('running') : t('runNow')}
              </Button>
            </span>
          </>
        }
      >
        <p className="mb-3 max-w-prose text-[13px] text-ink-600 dark:text-ink-300">{t('lead')}</p>
        {!canEdit && (
          <p role="status" className="mb-3 text-[12.5px] text-ink-500 dark:text-ink-400">
            {t('adminOnly')}
          </p>
        )}
        {!s.configured && (
          <p role="status" className="mb-3 text-[12.5px] text-ink-700 dark:text-ink-200" data-testid="not-configured">
            {t('notConfigured')}
          </p>
        )}
        <RunStatus state={s} runResult={run.data} runError={run.error} />

        <SettingsForm cfg={cfg} update={update} disabled={!canEdit} columns={columns} limits={s.limits} />

        <div className="mt-3 text-[12px] text-ink-500 dark:text-ink-400">
          {s.baseline ? (
            <p data-testid="baseline-info">
              {t('baselineInfo', {
                kind: t(`baselineKind.${s.baseline.kind === 'reference_window' ? 'reference_window' : 'training'}`),
                rows: formatNumber(s.baseline.rows ?? 0),
                date: formatDateTime(s.baseline.built_at),
              })}
              {s.baseline.fallback && ` ${t('baselineFallback')}`}
            </p>
          ) : (
            <p>{t('baselineNone')}</p>
          )}
        </div>
        <div className="mt-3">{saveBar}</div>
      </Card>

      <Card header={t('alerts.title')}>
        <MonitorAlerts deploymentId={deploymentId} canWrite={canWrite} />
      </Card>

      <Card header={t('dashboard.title')}>
        {windows.isPending ? (
          <p role="status" className="text-[13px] text-ink-500 dark:text-ink-400">
            {t('loading')}
          </p>
        ) : windows.isError ? (
          <p role="alert" className="text-[13px] text-danger-600 dark:text-danger-400">
            {errorMessage(windows.error)}
          </p>
        ) : (
          <MonitorDashboard windows={windows.data.windows} granularity={windows.data.granularity} task={s.task} customNames={customNames} />
        )}
      </Card>

      <Card
        header={
          <span className="flex items-center gap-1">
            {t('rules.title')}
            <HelpTip id="deploy.monitorRule" />
          </span>
        }
      >
        <RuleEditor rules={cfg.rules} catalog={s.catalog} limits={s.limits} disabled={!canEdit} onChange={(rules) => update({ rules })} />
        <div className="mt-3">{saveBar}</div>
      </Card>

      <Card header={t('custom.title')}>
        <CustomMetricEditor
          deploymentId={deploymentId}
          metrics={cfg.custom_metrics}
          limits={s.limits}
          disabled={!canEdit}
          onChange={(custom_metrics) => update({ custom_metrics })}
        />
        <div className="mt-3">{saveBar}</div>
      </Card>

      <Card
        header={
          <span className="flex items-center gap-1">
            {t('truth.title')}
            <HelpTip id="deploy.groundTruth" />
          </span>
        }
      >
        <GroundTruthCard deploymentId={deploymentId} predictUrl={endpoint.data?.url} maxPerCall={s.limits.ground_truth_max_per_call} />
      </Card>
    </div>
  );
}

function SaveBar({
  dirty,
  canSave,
  pending,
  error,
  onSave,
}: {
  dirty: boolean;
  canSave: boolean;
  pending: boolean;
  error: unknown;
  onSave: () => void;
}) {
  const { t } = useTranslation('modelmonitor');
  return (
    <div className="flex flex-wrap items-center gap-3">
      <Button variant="primary" icon={Save} disabled={!dirty || !canSave || pending} onClick={onSave}>
        {pending ? t('saving') : t('save')}
      </Button>
      {dirty && <span className="text-[12px] text-ink-500 dark:text-ink-400">{t('unsaved')}</span>}
      {error ? (
        <p role="alert" className="w-full text-[13px] text-danger-600 dark:text-danger-400" data-testid="save-error">
          {errorMessage(error)}
        </p>
      ) : null}
    </div>
  );
}

function RunStatus({
  state,
  runResult,
  runError,
}: {
  state: { last_run_at: string | null; last_status: string | null; last_error: string | null };
  runResult?: { status?: string; error?: string; computed?: number };
  runError: unknown;
}) {
  const { t } = useTranslation('modelmonitor');
  const failed = state.last_status === 'error' || !!state.last_error;
  return (
    <div className="mb-3 space-y-1 text-[12.5px]" aria-live="polite" data-testid="run-status">
      {state.last_run_at ? (
        <p className="flex flex-wrap items-center gap-2 text-ink-600 dark:text-ink-300">
          {t('lastRun', { date: formatDateTime(state.last_run_at) })}
          <span className={failed ? 'pill-danger' : 'pill-success'}>{failed ? t('statusError') : t('statusOk')}</span>
        </p>
      ) : (
        <p className="text-ink-500 dark:text-ink-400">{t('neverRun')}</p>
      )}
      {state.last_error && (
        <p className="text-danger-600 dark:text-danger-400" data-testid="last-error">
          {state.last_error}
        </p>
      )}
      {runResult && runResult.status !== 'error' && typeof runResult.computed === 'number' && (
        <p className="text-ink-600 dark:text-ink-300">{t('computed', { count: runResult.computed })}</p>
      )}
      {runResult?.status === 'error' && runResult.error && (
        <p role="alert" className="text-danger-600 dark:text-danger-400">
          {runResult.error}
        </p>
      )}
      {runError ? (
        <p role="alert" className="text-danger-600 dark:text-danger-400">
          {errorMessage(runError)}
        </p>
      ) : null}
    </div>
  );
}

function Field({ label, help, htmlFor, children }: { label: string; help?: ReactNode; htmlFor?: string; children: ReactNode }) {
  return (
    <div>
      <div className="mb-1 flex items-center gap-1 text-[12.5px] font-medium text-ink-700 dark:text-ink-300">
        <label htmlFor={htmlFor}>{label}</label>
        {help}
      </div>
      {children}
    </div>
  );
}

function SettingsForm({
  cfg,
  update,
  disabled,
  columns,
  limits,
}: {
  cfg: MonitorConfig;
  update: (p: Partial<MonitorConfig>) => void;
  disabled: boolean;
  columns: string[];
  limits: { max_segments: number; max_lookback_windows: number; max_label_delay_hours: number; max_explain_sample_rate: number; max_explain_per_day: number };
}) {
  const { t } = useTranslation('modelmonitor');
  const id = useId();
  const setGran = (g: Granularity) => {
    const wasDefault = cfg.lookback_windows === DEFAULT_LOOKBACK[cfg.granularity];
    update({ granularity: g, ...(wasDefault ? { lookback_windows: DEFAULT_LOOKBACK[g] } : {}) });
  };
  const ref = cfg.baseline.kind === 'reference_window' ? cfg.baseline : null;
  const setRef = (patch: { start?: string; end?: string }) =>
    update({
      baseline: {
        kind: 'reference_window',
        start: patch.start ?? ref?.start ?? '',
        end: patch.end ?? ref?.end ?? '',
      },
    });
  const embedKind = (c: string): 'off' | 'text' | 'embedding' =>
    (cfg.text_columns ?? []).includes(c) ? 'text' : (cfg.embedding_columns ?? []).includes(c) ? 'embedding' : 'off';
  const setEmbedKind = (c: string, kind: 'off' | 'text' | 'embedding') =>
    update({
      text_columns: [...(cfg.text_columns ?? []).filter((x) => x !== c), ...(kind === 'text' ? [c] : [])],
      embedding_columns: [...(cfg.embedding_columns ?? []).filter((x) => x !== c), ...(kind === 'embedding' ? [c] : [])],
    });
  const toggleSegment = (name: string, on: boolean) =>
    update({ segments: on ? [...cfg.segments, name] : cfg.segments.filter((x) => x !== name) });

  return (
    <div className="grid gap-4 md:grid-cols-2" data-testid="monitor-settings">
      <Field label={t('settings.window')} help={<HelpTip id="deploy.monitorWindow" />}>
        <SegmentedControl
          aria-label={t('settings.window')}
          value={cfg.granularity}
          options={GRANULARITIES.map((g) => ({ value: g, label: t(`granularity.${g}`), disabled }))}
          onChange={setGran}
        />
      </Field>
      <Field label={t('settings.lookback')} htmlFor={`${id}-look`}>
        <input
          id={`${id}-look`}
          className="input w-28"
          type="number"
          min={1}
          max={limits.max_lookback_windows}
          disabled={disabled}
          value={cfg.lookback_windows}
          onChange={(e) => update({ lookback_windows: clamp(Math.round(Number(e.target.value)), 1, limits.max_lookback_windows) })}
        />
        <p className="mt-1 text-[11.5px] text-ink-500 dark:text-ink-400">{t('settings.lookbackHint', { max: limits.max_lookback_windows })}</p>
      </Field>

      <Field label={t('settings.baseline')} help={<HelpTip id="deploy.monitorBaseline" />}>
        <SegmentedControl
          aria-label={t('settings.baseline')}
          value={cfg.baseline.kind}
          options={[
            { value: 'training', label: t('baselineKind.training'), disabled },
            { value: 'reference_window', label: t('baselineKind.reference_window'), disabled },
          ]}
          onChange={(k) => (k === 'training' ? update({ baseline: { kind: 'training' } }) : setRef({}))}
        />
        {ref && (
          <div className="mt-2 grid gap-2 sm:grid-cols-2">
            <div>
              <div className="flex items-center gap-1">
                <label htmlFor={`${id}-rs`} className="mb-1 block text-[11.5px] text-ink-600 dark:text-ink-300">
                {t('settings.refStart')}
              </label>
                <HelpTip id="deploy.monitorBaseline" />
              </div>
              <input id={`${id}-rs`} className="input w-full" type="datetime-local" disabled={disabled} value={toLocalInput(ref.start)} onChange={(e) => setRef({ start: fromLocalInput(e.target.value) })} />
            </div>
            <div>
              <div className="flex items-center gap-1">
                <label htmlFor={`${id}-re`} className="mb-1 block text-[11.5px] text-ink-600 dark:text-ink-300">
                {t('settings.refEnd')}
              </label>
                <HelpTip id="deploy.monitorBaseline" />
              </div>
              <input id={`${id}-re`} className="input w-full" type="datetime-local" disabled={disabled} value={toLocalInput(ref.end)} onChange={(e) => setRef({ end: fromLocalInput(e.target.value) })} />
            </div>
          </div>
        )}
      </Field>
      <Field label={t('settings.labelDelay')} htmlFor={`${id}-delay`} help={<HelpTip id="deploy.labelDelay" />}>
        <input
          id={`${id}-delay`}
          className="input w-28"
          type="number"
          min={0}
          max={limits.max_label_delay_hours}
          disabled={disabled}
          value={cfg.label_delay_hours}
          onChange={(e) => update({ label_delay_hours: clamp(Math.round(Number(e.target.value)), 0, limits.max_label_delay_hours) })}
        />
        <p className="mt-1 text-[11.5px] text-ink-500 dark:text-ink-400">{t('settings.labelDelayHint')}</p>
      </Field>

      <div className="md:col-span-2">
        <fieldset>
          <legend className="mb-1 flex items-center gap-1 text-[12.5px] font-medium text-ink-700 dark:text-ink-300">
            {t('settings.segments')}
            <HelpTip id="deploy.monitorSegments" />
          </legend>
          {columns.length === 0 ? (
            <p className="text-[12px] text-ink-500 dark:text-ink-400">{t('settings.segmentsNone')}</p>
          ) : (
            <ul className="flex max-h-40 flex-wrap gap-x-4 gap-y-1.5 overflow-y-auto">
              {columns.map((c) => {
                const on = cfg.segments.includes(c);
                return (
                  <li key={c} className="flex items-center gap-2 text-[13px] text-ink-800 dark:text-ink-100">
                    <Checkbox
                      checked={on}
                      disabled={disabled || (!on && cfg.segments.length >= limits.max_segments)}
                      aria-label={t('settings.segmentAria', { column: c })}
                      onChange={(v) => toggleSegment(c, v)}
                    />
                    {c}
                  </li>
                );
              })}
            </ul>
          )}
          <p className="mt-1 text-[11.5px] text-ink-500 dark:text-ink-400">{t('settings.segmentsHint', { max: limits.max_segments })}</p>
        </fieldset>
      </div>

      <div className="md:col-span-2" data-testid="embed-settings">
        <fieldset>
          <legend className="mb-1 flex items-center gap-1 text-[12.5px] font-medium text-ink-700 dark:text-ink-300">
            {t('settings.embed.title')}
            <HelpTip id="deploy.monitorEmbed" />
          </legend>
          {columns.length === 0 ? (
            <p className="text-[12px] text-ink-500 dark:text-ink-400">{t('settings.segmentsNone')}</p>
          ) : (
            <ul className="flex max-h-40 flex-wrap gap-x-4 gap-y-1.5 overflow-y-auto">
              {columns.map((c) => (
                <li key={c} className="flex items-center gap-2 text-[13px] text-ink-800 dark:text-ink-100">
                  {c}
                  <select
                    className="input !w-auto !py-0.5 text-[12px]"
                    aria-label={t('settings.embed.aria', { column: c })}
                    disabled={disabled}
                    value={embedKind(c)}
                    onChange={(e) => setEmbedKind(c, e.target.value as 'off' | 'text' | 'embedding')}
                  >
                    <option value="off">{t('settings.embed.off')}</option>
                    <option value="text" disabled={embedKind(c) !== 'text' && (cfg.text_columns ?? []).length >= MAX_EMBED_COLUMNS}>
                      {t('settings.embed.text')}
                    </option>
                    <option value="embedding" disabled={embedKind(c) !== 'embedding' && (cfg.embedding_columns ?? []).length >= MAX_EMBED_COLUMNS}>
                      {t('settings.embed.embedding')}
                    </option>
                  </select>
                </li>
              ))}
            </ul>
          )}
          <p className="mt-1 text-[11.5px] text-ink-500 dark:text-ink-400">{t('settings.embed.hint', { max: MAX_EMBED_COLUMNS })}</p>
        </fieldset>
      </div>

      <Field label={t('settings.sampleRate')} htmlFor={`${id}-rate`} help={<HelpTip id="deploy.explainSampling" />}>
        <div className="flex items-center gap-2">
          <input
            id={`${id}-rate`}
            className="input w-24"
            type="number"
            min={0}
            max={limits.max_explain_sample_rate * 100}
            step={0.5}
            disabled={disabled}
            value={Number((cfg.explain_sample_rate * 100).toFixed(2))}
            onChange={(e) => update({ explain_sample_rate: clamp(Number(e.target.value), 0, limits.max_explain_sample_rate * 100) / 100 })}
          />
          <span className="text-[13px] text-ink-600 dark:text-ink-300">%</span>
        </div>
        <p className="mt-1 text-[11.5px] text-ink-500 dark:text-ink-400">{t('settings.sampleRateHint', { max: limits.max_explain_sample_rate * 100 })}</p>
      </Field>
      <Field label={t('settings.perDay')} htmlFor={`${id}-day`}>
        <input
          id={`${id}-day`}
          className="input w-28"
          type="number"
          min={0}
          max={limits.max_explain_per_day}
          disabled={disabled}
          value={cfg.explain_max_per_day}
          onChange={(e) => update({ explain_max_per_day: clamp(Math.round(Number(e.target.value)), 0, limits.max_explain_per_day) })}
        />
        <p className="mt-1 text-[11.5px] text-ink-500 dark:text-ink-400">{t('settings.perDayHint', { max: formatNumber(limits.max_explain_per_day) })}</p>
      </Field>

      <Field label={t('settings.minRows')} htmlFor={`${id}-minrows`}>
        <input
          id={`${id}-minrows`}
          className="input w-28"
          type="number"
          min={10}
          disabled={disabled}
          value={cfg.min_rows}
          onChange={(e) => update({ min_rows: clamp(Math.round(Number(e.target.value)), 10, 100000) })}
        />
      </Field>
      <Field label={t('settings.minLabelled')} htmlFor={`${id}-minlab`}>
        <input
          id={`${id}-minlab`}
          className="input w-28"
          type="number"
          min={1}
          disabled={disabled}
          value={cfg.min_labelled}
          onChange={(e) => update({ min_labelled: clamp(Math.round(Number(e.target.value)), 1, 100000) })}
        />
      </Field>
    </div>
  );
}
