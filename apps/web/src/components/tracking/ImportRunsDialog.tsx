/**
 * Bring runs from elsewhere into a project: pull them from a tracking server
 * that speaks the MLflow REST protocol, or load W&B export files. Shows the
 * workspace's import jobs and refreshes them while one is running. The access
 * token lives in this component's state only: it is sent once and cleared.
 */
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useEffect, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { projectsApi } from '@/api/endpoints';
import { isImportActive, trackingReportsApi, type ImportJob } from '@/api/trackingReports';
import { Dialog } from '@/components/Dialog';
import { WithHelp, HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { Tabs } from '@/components/ui/Tabs';
import { formatDateTime, formatInteger } from '@/i18n/format';
import { HelpLabel } from '@/components/deploy/HelpLabel';

export interface ImportRunsDialogProps {
  open: boolean;
  onClose: () => void;
  wsId: string;
  /** Project to preselect. */
  projectId?: string | null;
}

type Tab = 'mlflow' | 'wandb';

export const MAX_IMPORT_RUNS = 5000;

const PILL: Record<string, string> = {
  queued: 'pill-neutral',
  running: 'pill-accent',
  succeeded: 'pill-success',
  partial: 'pill-accent',
  failed: 'pill-danger',
};

export function ImportRunsDialog({ open, onClose, wsId, projectId }: ImportRunsDialogProps) {
  const { t } = useTranslation('reports');
  const qc = useQueryClient();
  const [tab, setTab] = useState<Tab>('mlflow');
  const [project, setProject] = useState(projectId ?? '');
  const [url, setUrl] = useState('');
  const [token, setToken] = useState('');
  const [experiments, setExperiments] = useState('');
  const [maxRuns, setMaxRuns] = useState(1000);
  const [artifacts, setArtifacts] = useState(false);
  const [models, setModels] = useState(false);
  const [csv, setCsv] = useState<File | null>(null);
  const [history, setHistory] = useState<File[]>([]);
  const csvRef = useRef<HTMLInputElement>(null);
  const histRef = useRef<HTMLInputElement>(null);

  // The token never outlives the dialog.
  useEffect(() => {
    if (!open) setToken('');
  }, [open]);

  const projects = useQuery({
    queryKey: ['projects', wsId],
    queryFn: () => projectsApi.list(wsId),
    enabled: open && !!wsId,
  });
  const pid = project || projects.data?.[0]?.id || '';

  const jobs = useQuery({
    queryKey: ['tracking-imports', wsId],
    queryFn: () => trackingReportsApi.listImports(wsId),
    enabled: open && !!wsId,
    refetchInterval: (q) => ((q.state.data ?? []).some(isImportActive) ? 2000 : false),
  });

  const started = () => {
    void qc.invalidateQueries({ queryKey: ['tracking-imports', wsId] });
    void qc.invalidateQueries({ queryKey: ['tracking-run-search'] });
  };
  const fromServer = useMutation({
    mutationFn: () =>
      trackingReportsApi.importMlflow(wsId, {
        url: url.trim(),
        ...(token ? { token } : {}),
        project_id: pid,
        ...(experiments.trim()
          ? {
              experiment_names: experiments
                .split(/[\n,]/)
                .map((s) => s.trim())
                .filter(Boolean),
            }
          : {}),
        max_runs: Math.min(MAX_IMPORT_RUNS, Math.max(1, Math.round(maxRuns) || 1)),
        include_artifacts: artifacts,
        include_models: models,
      }),
    onSuccess: () => {
      setToken('');
      started();
    },
    onError: () => setToken(''),
  });
  const fromFiles = useMutation({
    mutationFn: () => trackingReportsApi.importWandb(wsId, { project_id: pid, runs_csv: csv, history }),
    onSuccess: () => {
      setCsv(null);
      setHistory([]);
      if (csvRef.current) csvRef.current.value = '';
      if (histRef.current) histRef.current.value = '';
      started();
    },
  });

  const serverReady = !!pid && /^https?:\/\/\S+$/i.test(url.trim());
  const filesReady = !!pid && (csv !== null || history.length > 0);

  return (
    <Dialog open={open} onClose={onClose} size="lg" title={t('import.title')} description={t('import.description')}>
      <div className="space-y-5">
        <div className="max-w-xs">
          <HelpLabel htmlFor="imp-project" help="workspace.project">
            {t('import.project')}
          </HelpLabel>
          <Select
            id="imp-project"
            value={pid}
            onChange={setProject}
            options={(projects.data ?? []).map((p) => ({ value: p.id, label: p.name }))}
          />
        </div>

        <Tabs
          aria-label={t('import.tabsAria')}
          value={tab}
          onChange={setTab}
          tabs={[
            { value: 'mlflow', label: t('import.tabs.mlflow') },
            { value: 'wandb', label: t('import.tabs.wandb') },
          ]}
        >
          {tab === 'mlflow' ? (
            <form
              className="space-y-3"
              onSubmit={(e) => {
                e.preventDefault();
                if (serverReady && !fromServer.isPending) fromServer.mutate();
              }}
              autoComplete="off"
              noValidate // an over-large run count is capped on send, not refused by the browser
            >
              <p className="flex items-center gap-1 text-sm text-ink-600 dark:text-ink-300">
                <WithHelp id="workspace.trkImportServer">{t('import.serverLead')}</WithHelp>
              </p>
              <HelpLabel help="workspace.trkImportUrl" label={t('import.url')} className="block text-sm">
                
                <input
                  className="input mt-1 w-full"
                  type="url"
                  inputMode="url"
                  placeholder="https://tracking.example.com"
                  value={url}
                  onChange={(e) => setUrl(e.target.value)}
                />
              </HelpLabel>
              <HelpLabel help="workspace.trkImportToken" label={<span className="inline-flex items-center gap-1">{t('import.token')}</span>} className="block text-sm">
                <input
                  className="input mt-1 w-full"
                  type="password"
                  autoComplete="new-password"
                  value={token}
                  onChange={(e) => setToken(e.target.value)}
                />
              </HelpLabel>
              <HelpLabel help="workspace.trkImportExperiments" label={t('import.experiments')} className="block text-sm">
                
                <input
                  className="input mt-1 w-full"
                  value={experiments}
                  placeholder={t('import.experimentsHint')}
                  onChange={(e) => setExperiments(e.target.value)}
                />
              </HelpLabel>
              <HelpLabel help="workspace.trkImportMaxRuns" label={t('import.maxRuns')} className="block max-w-[10rem] text-sm">
                
                <input
                  className="input mt-1 w-full"
                  type="number"
                  min={1}
                  max={MAX_IMPORT_RUNS}
                  value={maxRuns}
                  onChange={(e) => setMaxRuns(Number(e.target.value))}
                />
              </HelpLabel>
              <div className="flex flex-wrap gap-x-6 gap-y-2 text-sm">
                <span className="inline-flex items-center gap-1.5"><label className="inline-flex items-center gap-2">
                  <input type="checkbox" checked={artifacts} onChange={(e) => setArtifacts(e.target.checked)} />
                  {t('import.includeFiles')}
                </label><HelpTip id="workspace.trkImportFiles" /></span>
                <span className="inline-flex items-center gap-1.5"><label className="inline-flex items-center gap-2">
                  <input type="checkbox" checked={models} onChange={(e) => setModels(e.target.checked)} />
                  {t('import.includeModels')}
                </label><HelpTip id="workspace.trkImportModels" /></span>
              </div>
              {fromServer.isError && (
                <p role="alert" className="text-sm text-danger-600">
                  {errorMessage(fromServer.error)}
                </p>
              )}
              <button type="submit" className="btn-primary" disabled={!serverReady || fromServer.isPending}>
                {fromServer.isPending ? t('import.starting') : t('import.start')}
              </button>
            </form>
          ) : (
            <form
              className="space-y-3"
              onSubmit={(e) => {
                e.preventDefault();
                if (filesReady && !fromFiles.isPending) fromFiles.mutate();
              }}
            >
              <p className="flex items-center gap-1 text-sm text-ink-600 dark:text-ink-300">
                <WithHelp id="workspace.trkImportWandb">{t('import.wandbLead')}</WithHelp>
              </p>
              <HelpLabel help="workspace.trkImportCsv" label={t('import.csvFile')} className="block text-sm">
                
                <input
                  ref={csvRef}
                  className="mt-1 block w-full text-sm"
                  type="file"
                  accept=".csv,text/csv"
                  onChange={(e) => setCsv(e.target.files?.[0] ?? null)}
                />
              </HelpLabel>
              <HelpLabel help="workspace.trkImportHistory" label={t('import.historyFiles')} className="block text-sm">
                
                <input
                  ref={histRef}
                  className="mt-1 block w-full text-sm"
                  type="file"
                  accept=".json,.jsonl,application/json"
                  multiple
                  onChange={(e) => setHistory(Array.from(e.target.files ?? []))}
                />
              </HelpLabel>
              {fromFiles.isError && (
                <p role="alert" className="text-sm text-danger-600">
                  {errorMessage(fromFiles.error)}
                </p>
              )}
              <button type="submit" className="btn-primary" disabled={!filesReady || fromFiles.isPending}>
                {fromFiles.isPending ? t('import.uploading') : t('import.upload')}
              </button>
            </form>
          )}
        </Tabs>

        <section aria-labelledby="imp-jobs" className="space-y-2">
          <h3 id="imp-jobs" className="text-sm font-semibold">
            {t('import.jobs')}
          </h3>
          {jobs.isLoading ? (
            <p className="text-sm text-ink-500">{t('states.loading')}</p>
          ) : (jobs.data ?? []).length === 0 ? (
            <p className="text-sm text-ink-500">{t('import.noJobs')}</p>
          ) : (
            <ul className="divide-y divide-ink-100 rounded border border-ink-200 dark:divide-ink-800 dark:border-ink-800">
              {jobs.data!.map((j) => (
                <JobRow key={j.id} job={j} />
              ))}
            </ul>
          )}
        </section>
      </div>
    </Dialog>
  );
}

const COUNT_KEYS = ['runs', 'metrics', 'files', 'models', 'skipped', 'failed'] as const;

function JobRow({ job }: { job: ImportJob }) {
  const { t } = useTranslation('reports');
  const counts = COUNT_KEYS.filter((k) => typeof job.counts?.[k] === 'number');
  return (
    <li className="space-y-1 px-3 py-2 text-sm" data-testid="import-job">
      <div className="flex flex-wrap items-center gap-2">
        <span className={PILL[job.status] ?? 'pill-neutral'}>{t(`import.status.${job.status}`)}</span>
        <span className="min-w-0 flex-1 truncate font-mono text-xs">{job.source}</span>
        <span className="text-xs text-ink-500">{formatDateTime(job.created_at)}</span>
      </div>
      {counts.length > 0 && (
        <p className="text-xs text-ink-600 dark:text-ink-300">
          {counts.map((k) => `${t(`import.counts.${k}`)}: ${formatInteger(job.counts[k])}`).join(' · ')}
        </p>
      )}
      {job.error && (
        <p role="alert" className="break-words text-xs text-danger-600">
          {job.error}
        </p>
      )}
    </li>
  );
}
