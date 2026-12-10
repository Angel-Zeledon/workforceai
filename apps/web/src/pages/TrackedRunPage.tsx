/**
 * The page of a run logged from the user's own code (`source === "code"`).
 *
 * Tabs (URL `?tab=`): Metrics (one line chart per metric over steps), Params
 * and tags, Files (download, register an ONNX file as a model) and "Log from
 * your code" (copy-paste HTTP examples). The run polls every 4 s while it is
 * running, so a training loop can be watched live.
 */
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { Download, Rocket } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { authApi, trackingApi } from '@/api/endpoints';
import type { TrackingFileInfo, TrackingRun } from '@/api/types';
import { StepLineChart } from '@/components/tracking/StepLineChart';
import { loggingExamples } from '@/components/tracking/loggingExamples';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { CodeBox } from '@/components/ui/CodeBox';
import { WithHelp } from '@/components/ui/HelpTip';
import { PageHeader } from '@/components/ui/PageHeader';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { RunStatusPill } from '@/components/ui/StatusPill';
import { Tabs, type TabItem } from '@/components/ui/Tabs';
import { ExportRunDialog } from '@/components/integrations/ExportRunDialog';
import { useProjectAccess } from '@/hooks/useProjectAccess';
import { EMPTY_VALUE, formatBytes, formatDateTime, formatDecimal, formatDuration } from '@/i18n/format';
import { displayExperimentName } from '@/nav/routes';
import { useUrlTab } from '@/nav/useUrlTab';

type TabId = 'metrics' | 'params' | 'files' | 'howto';

export function TrackedRunPage({ runId }: { runId: string }) {
  const { t } = useTranslation('runs');
  const run = useQuery({
    queryKey: ['tracking-run', runId],
    queryFn: () => trackingApi.get(runId),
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
    { value: 'files', label: t('tracking.tabs.files'), badge: run.data?.counts.files || undefined },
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
        {tab.value === 'files' && <FilesPanel run={r} canEdit={canEdit} />}
        {tab.value === 'howto' && <HowTo run={r} />}
      </div>
    </div>
  );
}

function MetricsPanel({
  run,
  series,
  loading,
}: {
  run: TrackingRun;
  series: Record<string, { step: number; value: number }[]> | undefined;
  loading: boolean;
}) {
  const { t } = useTranslation('runs');
  const keys = Object.keys(series ?? {});
  if (loading) return <p className="text-sm text-ink-500">{t('tracking.loading')}</p>;
  if (keys.length === 0)
    return (
      <div className="rounded-xl border border-dashed border-ink-300 p-8 text-center dark:border-ink-700">
        <p className="text-sm font-semibold">{t('tracking.noMetricsTitle')}</p>
        <p className="mt-1 text-sm text-ink-500">{t('tracking.noMetricsBody')}</p>
      </div>
    );
  return (
    <div className="space-y-6">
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
            {Object.entries(run.metrics).map(([k, m]) => (
              <tr key={k} className="border-b border-ink-100 last:border-0 dark:border-ink-800">
                <td className="px-4 py-2 font-mono text-xs">{k}</td>
                <td className="px-4 py-2 text-right tabular-nums">{formatDecimal(m.value, 4)}</td>
                <td className="px-4 py-2 text-right tabular-nums">{m.step}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        {keys.map((k) => (
          <div key={k} className="card">
            <StepLineChart title={k} series={[{ label: run.name ?? run.id.slice(0, 8), points: series![k]! }]} />
          </div>
        ))}
      </div>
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

function ParamsPanel({ run }: { run: TrackingRun }) {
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

function saveBlob(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = name.split('/').pop() || 'file';
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

const PICKLE = /\.(pkl|pickle|joblib|sav)$/i;

function FilesPanel({ run, canEdit }: { run: TrackingRun; canEdit: boolean }) {
  const { t } = useTranslation('runs');
  const [registering, setRegistering] = useState<TrackingFileInfo | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const cfg = useQuery({ queryKey: ['auth', 'config'], queryFn: authApi.config, retry: false, staleTime: 5 * 60_000 });
  const onnxOff = cfg.data?.tracking_onnx_enabled === false;
  if (run.files.length === 0)
    return (
      <div className="rounded-xl border border-dashed border-ink-300 p-8 text-center dark:border-ink-700">
        <p className="text-sm font-semibold">{t('tracking.noFilesTitle')}</p>
        <p className="mt-1 text-sm text-ink-500">{t('tracking.noFilesBody')}</p>
      </div>
    );
  const download = async (f: TrackingFileInfo) => {
    setFailed(null);
    try {
      saveBlob(await trackingApi.downloadFile(run.id, f.name), f.name);
    } catch (e) {
      setFailed(errorMessage(e));
    }
  };
  return (
    <div className="space-y-3">
      {failed && (
        <p role="alert" className="text-sm text-danger-600 dark:text-danger-400">
          {failed}
        </p>
      )}
      <div className="card overflow-x-auto p-0">
        <table className="w-full text-sm">
          <thead className="border-b border-ink-200 text-ink-500 dark:border-ink-800">
            <tr>
              <th className="px-4 py-2 text-left font-medium">{t('tracking.file')}</th>
              <th className="px-4 py-2 text-right font-medium">{t('tracking.size')}</th>
              <th className="px-4 py-2" />
            </tr>
          </thead>
          <tbody>
            {run.files.map((f) => (
              <tr key={f.name} className="border-b border-ink-100 last:border-0 dark:border-ink-800">
                <td className="break-all px-4 py-2 font-mono text-xs">
                  {f.name}
                  {PICKLE.test(f.name) && (
                    <span className="ml-2 font-sans text-ink-500">{t('tracking.pickleNote')}</span>
                  )}
                </td>
                <td className="px-4 py-2 text-right tabular-nums">{formatBytes(f.size_bytes)}</td>
                <td className="px-4 py-2 text-right">
                  <span className="inline-flex gap-2">
                    {canEdit && /\.onnx$/i.test(f.name) && (
                      <Button
                        icon={Rocket}
                        disabled={onnxOff}
                        title={onnxOff ? t('tracking.onnxDisabled') : undefined}
                        onClick={() => setRegistering(f)}
                      >
                        {t('tracking.registerModel')}
                      </Button>
                    )}
                    {canEdit && onnxOff && /\.onnx$/i.test(f.name) && (
                      <span className="self-center text-xs text-ink-500">{t('tracking.onnxDisabled')}</span>
                    )}
                    <Button
                      icon={Download}
                      onClick={() => void download(f)}
                      aria-label={t('tracking.downloadFile', { name: f.name })}
                    >
                      {t('tracking.download')}
                    </Button>
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {registering && <RegisterDialog run={run} file={registering} onClose={() => setRegistering(null)} />}
    </div>
  );
}

function RegisterDialog({ run, file, onClose }: { run: TrackingRun; file: TrackingFileInfo; onClose: () => void }) {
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
          <label className="field">
            <span className="muted small">{t('tracking.modelName')}</span>
            <input className="input" value={name} maxLength={128} onChange={(e) => setName(e.target.value)} />
          </label>
          <label className="field">
            <span className="muted small">
              <WithHelp id="runs.trackingColumns">{t('tracking.inputColumns')}</WithHelp>
            </span>
            <input
              className="input"
              value={columns}
              placeholder="age, income, tenure"
              onChange={(e) => setColumns(e.target.value)}
            />
            <span className="hint">{t('tracking.inputColumnsHint')}</span>
          </label>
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

function HowTo({ run }: { run: TrackingRun }) {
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
