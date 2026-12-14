/**
 * The page of a run logged from the user's own code (`source === "code"`).
 *
 * Tabs (URL `?tab=`): Metrics (one line chart per metric, with smoothing, log
 * scale and x axis options; system metrics in their own section), Params and
 * tags, Inputs (datasets), Models (logged models), Files (artifact browser),
 * Notes and "Log from your code" (copy-paste HTTP examples). The run polls
 * every 4 s while it is running, so a training loop can be watched live.
 */
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { authApi, trackingApi } from '@/api/endpoints';
import type { TrackingPoint } from '@/api/types';
import type { TrackingRunV2 } from '@/api/tracking';
import { ArtifactBrowser } from '@/components/tracking/ArtifactBrowser';
import { RunInputs } from '@/components/tracking/RunInputs';
import { RunModels } from '@/components/tracking/RunModels';
import { RunNotes } from '@/components/tracking/RunNotes';
import { StepLineChart } from '@/components/tracking/StepLineChart';
import type { ChartSeries, XMode } from '@/components/tracking/chartMath';
import { loggingExamples } from '@/components/tracking/loggingExamples';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { CodeBox } from '@/components/ui/CodeBox';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { PageHeader } from '@/components/ui/PageHeader';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { SegmentedControl } from '@/components/ui/SegmentedControl';
import { Slider } from '@/components/ui/Slider';
import { RunStatusPill } from '@/components/ui/StatusPill';
import { Switch } from '@/components/ui/Switch';
import { Tabs, type TabItem } from '@/components/ui/Tabs';
import { ExportRunDialog } from '@/components/integrations/ExportRunDialog';
import { useProjectAccess } from '@/hooks/useProjectAccess';
import { EMPTY_VALUE, formatDateTime, formatDecimal, formatDuration } from '@/i18n/format';
import { displayExperimentName } from '@/nav/routes';
import { useUrlTab } from '@/nav/useUrlTab';
import { HelpLabel } from '@/components/deploy/HelpLabel';

type TabId = 'metrics' | 'params' | 'inputs' | 'models' | 'files' | 'notes' | 'howto';

export function TrackedRunPage({ runId }: { runId: string }) {
  const { t } = useTranslation('runs');
  const { t: tt } = useTranslation('tracking');
  const run = useQuery({
    queryKey: ['tracking-run', runId],
    queryFn: () => trackingApi.get(runId) as Promise<TrackingRunV2>,
    refetchInterval: (q) => (q.state.data?.status === 'running' ? 4000 : false),
  });
  const metrics = useQuery({
    queryKey: ['tracking-metrics', runId, run.data?.counts.metric_points ?? 0],
    queryFn: () => trackingApi.metrics(runId),
    enabled: !!run.data,
  });
  const { canEdit } = useProjectAccess(run.data?.project_id);
  const [exportOpen, setExportOpen] = useState(false);

  const tabs: TabItem<TabId>[] = [
    { value: 'metrics', label: t('tracking.tabs.metrics'), badge: run.data?.counts.metrics || undefined },
    { value: 'params', label: t('tracking.tabs.params'), badge: run.data?.counts.params || undefined },
    { value: 'inputs', label: tt('tabs.inputs'), badge: run.data?.inputs?.length || undefined },
    { value: 'models', label: tt('tabs.models'), badge: run.data?.models?.length || undefined },
    { value: 'files', label: t('tracking.tabs.files'), badge: run.data?.counts.files || undefined },
    { value: 'notes', label: tt('tabs.notes'), badge: run.data?.notes ? '1' : undefined },
    { value: 'howto', label: t('tracking.tabs.howto') },
  ];
  const tab = useUrlTab<TabId>({ tabs, defaultValue: 'metrics', 'aria-label': t('tracking.tabsAria') });

  if (run.isLoading) return <p className="py-6 text-sm text-ink-500">{t('runPage.loading')}</p>;
  if (run.isError || !run.data)
    return <RetryErrorCard error={run.error} onRetry={() => void run.refetch()} />;
  const r = run.data;
  const base = r.workspace_id && r.project_id ? `/workspaces/${r.workspace_id}/projects/${r.project_id}` : null;

  const meta = (
    <>
      <span className="pill-accent">{t('tracking.fromCode')}</span>
      {r.experiment_name && <span>{displayExperimentName(r.experiment_name)}</span>}
      {r.duration_ms != null && <span>{t('tracking.ranFor', { duration: formatDuration(r.duration_ms) })}</span>}
      {r.started_at && <span>{t('runResults.started', { date: formatDateTime(r.started_at) })}</span>}
      {r.parent_run_id && (
        <span className="inline-flex items-center gap-1">
          <Link to={`/runs/${r.parent_run_id}`} className="text-accent-600 hover:underline dark:text-accent-400">
            {tt('run.parent', { id: r.parent_run_id.slice(0, 8) })}
          </Link>
          <HelpTip id="runs.trackingParent" />
        </span>
      )}
      {!!r.children && base && (
        <Link
          to={`${base}/tracking?parent=${encodeURIComponent(r.id)}`}
          className="text-accent-600 hover:underline dark:text-accent-400"
        >
          {tt('run.children', { count: r.children })}
        </Link>
      )}
      {base && (
        <Link to={`${base}/tracking`} className="text-accent-600 hover:underline dark:text-accent-400">
          {tt('run.trackingLink')}
        </Link>
      )}
      {base && (
        <Link to={`${base}/runs`} className="text-accent-600 hover:underline dark:text-accent-400">
          {t('tracking.allRuns')}
        </Link>
      )}
    </>
  );

  return (
    <div className="space-y-6">
      <PageHeader
        title={r.name || t('tracking.untitled', { id: r.id.slice(0, 8) })}
        status={<RunStatusPill status={r.status} />}
        meta={<span className="inline-flex flex-wrap items-center gap-x-3 gap-y-1">{meta}</span>}
        tabs={<Tabs {...tab.tabsProps} />}
        overflow={canEdit ? [{ label: t('trackerExport.menu'), onSelect: () => setExportOpen(true) }] : undefined}
      />
      <ExportRunDialog
        workspaceId={r.workspace_id}
        runId={r.id}
        open={exportOpen}
        onClose={() => setExportOpen(false)}
      />
      <div {...tab.panelProps}>
        {tab.value === 'metrics' && <MetricsPanel run={r} series={metrics.data} loading={metrics.isLoading} />}
        {tab.value === 'params' && <ParamsPanel run={r} />}
        {tab.value === 'inputs' && <RunInputs run={r} />}
        {tab.value === 'models' && <RunModels run={r} canEdit={canEdit} />}
        {tab.value === 'files' && <FilesPanel run={r} canEdit={canEdit} />}
        {tab.value === 'notes' && <RunNotes run={r} canEdit={canEdit} />}
        {tab.value === 'howto' && <HowTo run={r} />}
      </div>
    </div>
  );
}

const SYSTEM_PREFIX = 'system/';

function MetricsPanel({
  run,
  series,
  loading,
}: {
  run: TrackingRunV2;
  series: Record<string, TrackingPoint[]> | undefined;
  loading: boolean;
}) {
  const { t } = useTranslation('runs');
  const { t: tt } = useTranslation('tracking');
  const [smoothing, setSmoothing] = useState(0);
  const [logY, setLogY] = useState(false);
  const [xMode, setXMode] = useState<XMode>('step');
  const keys = Object.keys(series ?? {});
  const t0 = useMemo(() => {
    const all = keys.flatMap((k) => series![k]!.map((p) => p.timestamp)).filter((v) => Number.isFinite(v));
    return all.length ? Math.min(...all) : 0;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [series]);
  if (loading) return <p className="text-sm text-ink-500">{t('tracking.loading')}</p>;
  if (keys.length === 0)
    return (
      <div className="rounded-xl border border-dashed border-ink-300 p-8 text-center dark:border-ink-700">
        <p className="text-sm font-semibold">{t('tracking.noMetricsTitle')}</p>
        <p className="mt-1 text-sm text-ink-500">{t('tracking.noMetricsBody')}</p>
      </div>
    );
  const label = run.name ?? run.id.slice(0, 8);
  const pointsOf = (k: string): ChartSeries['points'] =>
    series![k]!.map((p) => ({
      step: xMode === 'step' ? p.step : xMode === 'time' ? p.timestamp : (p.timestamp - t0) / 1000,
      value: p.value,
    }));
  const chart = (k: string) => (
    <div key={k} className="card">
      <StepLineChart
        title={k}
        series={[{ label, points: pointsOf(k) }]}
        smoothing={smoothing}
        logY={logY}
        xMode={xMode}
      />
    </div>
  );
  const plain = keys.filter((k) => !k.startsWith(SYSTEM_PREFIX));
  const system = keys.filter((k) => k.startsWith(SYSTEM_PREFIX));
  const finals = Object.entries(run.metrics).filter(([k]) => !k.startsWith(SYSTEM_PREFIX));
  return (
    <div className="space-y-6">
      <div className="card flex flex-wrap items-end gap-x-6 gap-y-3">
        <div className="min-w-[14rem] flex-1">
          <span className="muted small">
            <WithHelp id="runs.trackingSmoothing">{tt('chart.smoothing')}</WithHelp>
          </span>
          <Slider min={0} max={0.99} step={0.01} value={smoothing} onChange={setSmoothing} aria-label={tt('chart.smoothing')} />
        </div>
        <div className="flex items-center gap-2 text-sm">
          <label className="flex items-center gap-2">
            <Switch checked={logY} onChange={setLogY} aria-label={tt('chart.logY')} />
            {tt('chart.logY')}
          </label>
          <HelpTip id="runs.trackingLogScale" />
        </div>
        <div>
          <span className="muted small">
            <WithHelp id="runs.trackingXAxis">{tt('chart.xAxis')}</WithHelp>
          </span>
          <SegmentedControl
            aria-label={tt('chart.xAxis')}
            value={xMode}
            onChange={setXMode}
            options={[
              { value: 'step', label: tt('chart.x.step') },
              { value: 'time', label: tt('chart.x.time') },
              { value: 'relative', label: tt('chart.x.relative') },
            ]}
          />
        </div>
      </div>
      {finals.length > 0 && (
        <div className="card overflow-x-auto p-0">
          <table className="w-full text-sm">
            <thead className="border-b border-ink-200 text-ink-500 dark:border-ink-800">
              <tr>
                <th className="px-4 py-2 text-left font-medium">
                  <WithHelp id="runs.trackingMetric">{t('tracking.metric')}</WithHelp>
                </th>
                <th className="px-4 py-2 text-right font-medium">{t('tracking.lastValue')}</th>
                <th className="px-4 py-2 text-right font-medium">
                  <WithHelp id="runs.trackingStep">{t('tracking.lastStep')}</WithHelp>
                </th>
              </tr>
            </thead>
            <tbody>
              {finals.map(([k, m]) => (
                <tr key={k} className="border-b border-ink-100 last:border-0 dark:border-ink-800">
                  <td className="px-4 py-2 font-mono text-xs">{k}</td>
                  <td className="px-4 py-2 text-right tabular-nums">{formatDecimal(m.value, 4)}</td>
                  <td className="px-4 py-2 text-right tabular-nums">{m.step}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div className="grid gap-4 lg:grid-cols-2">{plain.map(chart)}</div>
      {system.length > 0 && (
        <section className="space-y-3">
          <h2 className="text-sm font-semibold">
            <WithHelp id="runs.trackingSystemMetrics">{tt('chart.system')}</WithHelp>
          </h2>
          <div className="grid gap-4 lg:grid-cols-2">{system.map(chart)}</div>
        </section>
      )}
    </div>
  );
}

function KeyValueTable({ rows, empty }: { rows: [string, string][]; empty: string }) {
  if (rows.length === 0) return <p className="text-sm text-ink-500">{empty}</p>;
  return (
    <div className="card overflow-x-auto p-0">
      <table className="w-full text-sm">
        <tbody>
          {rows.map(([k, v]) => (
            <tr key={k} className="border-b border-ink-100 last:border-0 dark:border-ink-800">
              <td className="w-1/3 px-4 py-2 align-top font-mono text-xs">{k}</td>
              <td className="break-all px-4 py-2 font-mono text-xs">{v === '' ? EMPTY_VALUE : v}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ParamsPanel({ run }: { run: TrackingRunV2 }) {
  const { t } = useTranslation('runs');
  return (
    <div className="space-y-6">
      <section className="space-y-2">
        <h2 className="text-sm font-semibold">
          <WithHelp id="runs.trackingParams">{t('tracking.params')}</WithHelp>
        </h2>
        <KeyValueTable rows={Object.entries(run.params)} empty={t('tracking.noParams')} />
      </section>
      <section className="space-y-2">
        <h2 className="text-sm font-semibold">{t('tracking.tags')}</h2>
        <KeyValueTable rows={Object.entries(run.tags)} empty={t('tracking.noTags')} />
      </section>
    </div>
  );
}

function FilesPanel({ run, canEdit }: { run: TrackingRunV2; canEdit: boolean }) {
  const [registering, setRegistering] = useState<string | null>(null);
  const cfg = useQuery({ queryKey: ['auth', 'config'], queryFn: authApi.config, retry: false, staleTime: 5 * 60_000 });
  const onnxOff = cfg.data?.tracking_onnx_enabled === false;
  return (
    <>
      <ArtifactBrowser runId={run.id} canEdit={canEdit} onnxOff={onnxOff} onRegisterOnnx={setRegistering} />
      {registering && <RegisterDialog run={run} file={{ name: registering }} onClose={() => setRegistering(null)} />}
    </>
  );
}

function RegisterDialog({ run, file, onClose }: { run: TrackingRunV2; file: { name: string }; onClose: () => void }) {
  const { t } = useTranslation('runs');
  const qc = useQueryClient();
  const [name, setName] = useState(
    (run.name || file.name.replace(/\.onnx$/i, '')).slice(0, 128),
  );
  const [columns, setColumns] = useState('');
  const m = useMutation({
    mutationFn: () =>
      trackingApi.registerModel(run.id, {
        file: file.name,
        name: name.trim(),
        input_columns: columns.trim() ? columns.split(',').map((c) => c.trim()).filter(Boolean) : undefined,
      }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['pipelines'] }),
  });
  return (
    <Dialog
      open
      onClose={onClose}
      title={t('tracking.registerTitle')}
      description={t('tracking.registerBody')}
      footer={
        m.isSuccess ? (
          <Link className="btn-primary" to={`/workspaces/${run.workspace_id}/models`}>
            {t('tracking.openModels')}
          </Link>
        ) : (
          <>
            <Button onClick={onClose}>{t('actions.cancel', { ns: 'common' })}</Button>
            <Button variant="primary" disabled={!name.trim() || m.isPending} onClick={() => m.mutate()}>
              {m.isPending ? t('tracking.registering') : t('tracking.registerModel')}
            </Button>
          </>
        )
      }
    >
      {m.isSuccess ? (
        <p className="text-sm">{t('tracking.registered', { name: m.data.name, version: m.data.version })}</p>
      ) : (
        <div className="space-y-3">
          <HelpLabel help="runs.trkModelName" label={<span className="muted small">{t('tracking.modelName')}</span>} className="field">
            
            <input className="input" value={name} maxLength={128} onChange={(e) => setName(e.target.value)} />
          </HelpLabel>
          <HelpLabel help="runs.trackingColumns" label={<span className="muted small">{t('tracking.inputColumns')}</span>} className="field">
            <input
              className="input"
              value={columns}
              placeholder="age, income, tenure"
              onChange={(e) => setColumns(e.target.value)}
            />
            <span className="hint">{t('tracking.inputColumnsHint')}</span>
          </HelpLabel>
          {m.isError && (
            <p role="alert" className="text-sm text-danger-600 dark:text-danger-400">
              {errorMessage(m.error)}
            </p>
          )}
        </div>
      )}
    </Dialog>
  );
}

function HowTo({ run }: { run: TrackingRunV2 }) {
  const { t } = useTranslation('runs');
  const ex = loggingExamples(window.location.origin, run.experiment_id, run.id);
  return (
    <div className="space-y-5">
      <p className="text-sm text-ink-600 dark:text-ink-300">
        <WithHelp id="runs.trackingKey">{t('tracking.howtoIntro')}</WithHelp>
      </p>
      {(['curl', 'python', 'js'] as const).map((k) => (
        <section key={k} className="space-y-1.5">
          <h2 className="text-sm font-semibold">{t(`tracking.example.${k}`)}</h2>
          <CodeBox raw>{ex[k]}</CodeBox>
        </section>
      ))}
      <p className="text-xs text-ink-500">{t('tracking.howtoCompat')}</p>
    </div>
  );
}
