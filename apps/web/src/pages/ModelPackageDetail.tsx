/**
 * /workspaces/:wsId/model-packages/:packageId — one model package: what it is
 * (framework, inputs and outputs, files), where it came from (training job or
 * import) and its registry version; serve it on one of your machines (GPU
 * optional), try a prediction, score a whole data source to a CSV file, and
 * for ONNX models make a copy the server itself can serve.
 */
import { useState, type ReactNode } from 'react';
import { EnvironmentPicker } from '@/components/training/EnvironmentPicker';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Boxes, Download, Play, Square, Trash2 } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { computeAgentsApi, dataSourcesApi } from '@/api/endpoints';
import {
  FINISHED_STATUSES,
  modelPackagesApi,
  trainingJobsApi,
  type ModelPackage,
  type SignatureField,
} from '@/api/training';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { PlanLimitNotice } from '@/components/PlanLimitNotice';
import { CodeBox } from '@/components/ui/CodeBox';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { PageHeader } from '@/components/ui/PageHeader';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { RunStatusPill } from '@/components/ui/StatusPill';
import { Switch } from '@/components/ui/Switch';
import { batchFilename, exampleRows, parsePredictRows } from '@/components/training/training.helpers';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { EMPTY_VALUE, formatBytes, formatDate, formatDateTime, formatInteger } from '@/i18n/format';
import { ServingPill } from '@/pages/ModelPackages';

const LINK = 'font-medium text-accent-700 hover:underline dark:text-accent-300';
const H2 = 'text-sm font-semibold text-ink-900 dark:text-ink-50';

function Row({ label, children }: { label: ReactNode; children: ReactNode }) {
  return (
    <div className="grid gap-1 py-2 sm:grid-cols-[10rem_1fr] sm:gap-4">
      <dt className="text-xs font-medium text-ink-500 dark:text-ink-400">{label}</dt>
      <dd className="min-w-0 text-sm text-ink-800 dark:text-ink-100">{children}</dd>
    </div>
  );
}

function FieldTable({ caption, fields }: { caption: string; fields: SignatureField[] }) {
  const { t } = useTranslation('training');
  return (
    <div className="overflow-x-auto table-scroll">
      <table className="w-full text-sm">
        <caption className="pb-1 text-left text-xs font-medium text-ink-500 dark:text-ink-400">{caption}</caption>
        <thead className="text-left text-xs text-ink-500 dark:text-ink-400">
          <tr>
            <th className="py-1.5 pr-3 font-medium">{t('pkg.signature.name')}</th>
            <th className="py-1.5 pr-3 font-medium">{t('pkg.signature.type')}</th>
            <th className="py-1.5 font-medium">{t('pkg.signature.shape')}</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-ink-100 font-mono text-xs dark:divide-ink-800" data-i18n-ignore>
          {fields.map((f) => (
            <tr key={f.name}>
              <td className="py-1.5 pr-3">{f.name}</td>
              <td className="py-1.5 pr-3">{f.type}</td>
              <td className="py-1.5">{f.shape ? `[${f.shape.join(', ')}]` : EMPTY_VALUE}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ServingCard({ pkg, canWrite }: { pkg: ModelPackage; canWrite: boolean }) {
  const { t } = useTranslation('training');
  const qc = useQueryClient();
  const [agentId, setAgentId] = useState('');
  const [gpu, setGpu] = useState(pkg.gpu);
  const [envId, setEnvId] = useState(pkg.environment_id ?? '');
  const [confirmStop, setConfirmStop] = useState(false);
  const agents = useQuery({
    queryKey: ['compute-agents', pkg.workspace_id],
    queryFn: () => computeAgentsApi.list(pkg.workspace_id),
  });
  const online = (agents.data ?? []).filter((a) => a.status === 'online');
  const onPackage = (p: ModelPackage) => qc.setQueryData(['model-package', pkg.id], p);
  const serve = useMutation({
    mutationFn: () => modelPackagesApi.serve(pkg.id, {
        agent_id: agentId || undefined,
        gpu,
        // Left out when unchanged: the server keeps the package's own environment.
        environment_id: envId && envId !== pkg.environment_id ? envId : undefined,
      }),
    onSuccess: onPackage,
  });
  const stop = useMutation({
    mutationFn: () => modelPackagesApi.stop(pkg.id),
    onSuccess: (p) => {
      setConfirmStop(false);
      onPackage(p);
    },
  });
  const s = pkg.serving;
  const live = s.status === 'starting' || s.status === 'ready';

  return (
    <section className="card space-y-3" aria-labelledby="pkg-serving">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="pkg-serving" className={H2}>
          <WithHelp id="training.serving">{t('pkg.serve.title')}</WithHelp>
        </h2>
        <ServingPill status={s.status} />
      </div>
      {live ? (
        <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
          <p className="text-sm text-ink-700 dark:text-ink-200">
            {t('pkg.serve.onAgent', { agent: s.agent_name ?? EMPTY_VALUE })}
            {s.gpu ? ` · ${t('pkg.serve.withGpu')}` : ''}
          </p>
          {canWrite && (
            <button
              type="button"
              className="btn-secondary"
              onClick={() => {
                stop.reset();
                setConfirmStop(true);
              }}
            >
              <Square size={14} aria-hidden /> {t('pkg.serve.stop')}
            </button>
          )}
        </div>
      ) : canWrite ? (
        agents.data && online.length === 0 ? (
          <p className="text-sm text-ink-500">{t('pkg.serve.noAgents')}</p>
        ) : (
          <div className="flex flex-col gap-3 sm:flex-row sm:items-end">
            <div className="min-w-0 flex-1">
              <label className="field" htmlFor="serve-agent">
                {t('pkg.serve.agent')}
              </label>
              <select id="serve-agent" className="input" value={agentId} onChange={(e) => setAgentId(e.target.value)}>
                <option value="">{t('pkg.serve.anyAgent')}</option>
                {online.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.name}
                  </option>
                ))}
              </select>
            </div>
            <div className="min-w-0 flex-1">
              <label className="field" htmlFor="serve-env">
                {t('env.picker.servePick')}
              </label>
              <EnvironmentPicker
                wsId={pkg.workspace_id}
                id="serve-env"
                value={envId}
                onChange={setEnvId}
                emptyLabel={t('env.picker.serveNone')}
              />
            </div>
            <div className="flex items-center gap-2 pb-2 text-sm text-ink-800 dark:text-ink-100">
              <Switch checked={gpu} onChange={setGpu} aria-label={t('pkg.serve.useGpu')} />
              <span aria-hidden>{t('pkg.serve.useGpu')}</span>
              <HelpTip id="training.gpuServing" />
            </div>
            <button type="button" className="btn-primary" disabled={serve.isPending} onClick={() => serve.mutate()}>
              <Play size={14} aria-hidden /> {serve.isPending ? t('pkg.serve.starting') : t('pkg.serve.start')}
            </button>
          </div>
        )
      ) : null}
      {s.status === 'failed' && s.error ? (
        <p role="alert" className="error">
          {s.error}
        </p>
      ) : null}
      {serve.error ? <PlanLimitNotice error={serve.error} workspaceId={pkg.workspace_id} /> : null}
      <ConfirmDialog
        open={confirmStop}
        title={t('pkg.serve.stopTitle')}
        body={t('pkg.serve.stopBody')}
        confirmLabel={t('pkg.serve.stop')}
        pending={stop.isPending}
        error={stop.error ? errorMessage(stop.error) : undefined}
        onConfirm={() => stop.mutate()}
        onClose={() => setConfirmStop(false)}
      />
    </section>
  );
}

function PredictCard({ pkg }: { pkg: ModelPackage }) {
  const { t } = useTranslation('training');
  const [text, setText] = useState(() => exampleRows(pkg.signature));
  const [local, setLocal] = useState<'invalidJson' | 'tooMany' | null>(null);
  const predict = useMutation({
    mutationFn: (rows: Record<string, unknown>[]) => modelPackagesApi.predict(pkg.id, rows),
  });
  const ready = pkg.serving.status === 'ready';
  return (
    <section className="card space-y-3" aria-labelledby="pkg-predict">
      <h2 id="pkg-predict" className={H2}>
        <WithHelp id="training.testPrediction">{t('pkg.predict.title')}</WithHelp>
      </h2>
      <div>
        <label className="field" htmlFor="predict-rows">
          {t('pkg.predict.rows')}
        </label>
        <textarea
          id="predict-rows"
          className="input min-h-[7rem] font-mono text-xs"
          spellCheck={false}
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
        <p className="hint mt-1">{ready ? t('pkg.predict.hint') : t('pkg.predict.needsServing')}</p>
      </div>
      {local ? <p className="error">{t(`pkg.predict.${local}`)}</p> : null}
      {predict.error ? <p role="alert" className="error">{errorMessage(predict.error)}</p> : null}
      <div className="flex justify-end">
        <button
          type="button"
          className="btn-primary"
          disabled={!ready || predict.isPending}
          onClick={() => {
            const parsed = parsePredictRows(text);
            if (!parsed.ok) {
              setLocal(parsed.error);
              return;
            }
            setLocal(null);
            predict.mutate(parsed.rows);
          }}
        >
          {predict.isPending ? t('pkg.predict.running') : t('pkg.predict.run')}
        </button>
      </div>
      {predict.data ? (
        <div className="space-y-1">
          <p className="text-xs font-medium text-ink-500 dark:text-ink-400">
            {t('pkg.predict.result')} · {t('pkg.predict.latency', { ms: formatInteger(predict.data.latency_ms) })}
          </p>
          <CodeBox raw className="max-h-64 overflow-auto">
            {JSON.stringify(predict.data.predictions, null, 2)}
          </CodeBox>
        </div>
      ) : null}
    </section>
  );
}

function BatchCard({ pkg, canWrite }: { pkg: ModelPackage; canWrite: boolean }) {
  const { t } = useTranslation('training');
  const qc = useQueryClient();
  const [sourceId, setSourceId] = useState('');
  const [downloadError, setDownloadError] = useState<unknown>(null);
  const sources = useQuery({
    queryKey: ['data-sources', pkg.workspace_id],
    queryFn: () => dataSourcesApi.list(pkg.workspace_id),
    enabled: canWrite,
  });
  const batches = useQuery({
    queryKey: ['package-batches', pkg.id],
    queryFn: () => modelPackagesApi.batches(pkg.id),
    refetchInterval: (q) => ((q.state.data ?? []).some((b) => !FINISHED_STATUSES.has(b.status)) ? 5000 : false),
  });
  const start = useMutation({
    mutationFn: () => modelPackagesApi.batch(pkg.id, { input: { kind: 'data_source', id: sourceId } }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['package-batches', pkg.id] }),
  });
  const download = useMutation({
    mutationFn: (jobId: string) => modelPackagesApi.downloadBatch(jobId, batchFilename(pkg.name, jobId)),
    onMutate: () => setDownloadError(null),
    onError: (e) => setDownloadError(e),
  });
  const rows = batches.data ?? [];

  return (
    <section className="card space-y-3" aria-labelledby="pkg-batch">
      <h2 id="pkg-batch" className={H2}>
        <WithHelp id="training.batchScoring">{t('pkg.batch.title')}</WithHelp>
      </h2>
      <p className="hint -mt-1">{t('pkg.batch.hint')}</p>
      {canWrite && (
        <div className="flex flex-col gap-3 sm:flex-row sm:items-end">
          <div className="min-w-0 flex-1">
            <label className="field" htmlFor="batch-source">
              {t('pkg.batch.source')}
            </label>
            <select id="batch-source" className="input" value={sourceId} onChange={(e) => setSourceId(e.target.value)}>
              <option value="">{t('pkg.batch.pick')}</option>
              {(sources.data ?? []).map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </select>
          </div>
          <button
            type="button"
            className="btn-primary"
            disabled={!sourceId || start.isPending}
            onClick={() => start.mutate()}
          >
            {start.isPending ? t('pkg.batch.starting') : t('pkg.batch.start')}
          </button>
        </div>
      )}
      {start.isSuccess ? (
        <p role="status" className="text-sm text-success-700 dark:text-success-400">
          {t('pkg.batch.started')}
        </p>
      ) : null}
      {start.error ? <PlanLimitNotice error={start.error} workspaceId={pkg.workspace_id} /> : null}
      {downloadError ? <p role="alert" className="error">{errorMessage(downloadError)}</p> : null}
      <h3 className="pt-1 text-xs font-medium text-ink-500 dark:text-ink-400">{t('pkg.batch.list')}</h3>
      {batches.data && rows.length === 0 ? (
        <p className="hint">{t('pkg.batch.empty')}</p>
      ) : (
        <ul className="divide-y divide-ink-100 dark:divide-ink-800">
          {rows.map((b) => (
            <li key={b.job_id} className="flex flex-col gap-2 py-2 sm:flex-row sm:items-center sm:justify-between">
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
                <RunStatusPill status={b.status} />
                <span className="text-ink-600 dark:text-ink-300">{formatDateTime(b.created_at)}</span>
                {b.rows !== null ? (
                  <span className="tabular-nums text-ink-600 dark:text-ink-300">
                    {t('pkg.batch.columns.rows')}: {formatInteger(b.rows)}
                  </span>
                ) : null}
                {b.error ? <span className="text-xs text-danger-700 dark:text-danger-400">{b.error}</span> : null}
              </div>
              {b.status === 'succeeded' && (
                <button
                  type="button"
                  className="btn-secondary self-start text-xs sm:self-auto"
                  disabled={download.isPending && download.variables === b.job_id}
                  onClick={() => download.mutate(b.job_id)}
                >
                  <Download size={13} aria-hidden />{' '}
                  {download.isPending && download.variables === b.job_id
                    ? t('pkg.batch.downloading')
                    : t('pkg.batch.download')}
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function ServerModelCard({ pkg, canWrite }: { pkg: ModelPackage; canWrite: boolean }) {
  const { t } = useTranslation('training');
  const qc = useQueryClient();
  const make = useMutation({
    mutationFn: () => modelPackagesApi.serverModel(pkg.id, { name: pkg.name }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['model-package', pkg.id] }),
  });
  const deployments = `/workspaces/${pkg.workspace_id}/deployments`;
  return (
    <section className="card space-y-3" aria-labelledby="pkg-server-model">
      <h2 id="pkg-server-model" className={H2}>
        <WithHelp id="training.serverModel">{t('pkg.serverModel.title')}</WithHelp>
      </h2>
      <p className="text-sm text-ink-600 dark:text-ink-300">{t('pkg.serverModel.body')}</p>
      {make.data ? (
        <p role="status" className="text-sm text-success-700 dark:text-success-400">
          {t('pkg.serverModel.done', { name: make.data.name, version: make.data.version })}{' '}
          <Link to={deployments} className={LINK}>
            {t('pkg.serverModel.deploy')}
          </Link>
        </p>
      ) : pkg.server_model_id ? (
        <p className="text-sm text-ink-700 dark:text-ink-200">
          {t('pkg.serverModel.exists')}{' '}
          <Link to={deployments} className={LINK}>
            {t('pkg.serverModel.deploy')}
          </Link>
        </p>
      ) : canWrite ? (
        <button type="button" className="btn-secondary" disabled={make.isPending} onClick={() => make.mutate()}>
          {make.isPending ? t('pkg.serverModel.making') : t('pkg.serverModel.make')}
        </button>
      ) : null}
      {make.error ? <PlanLimitNotice error={make.error} workspaceId={pkg.workspace_id} /> : null}
    </section>
  );
}

function DeletePackageCard({ pkg }: { pkg: ModelPackage }) {
  const { t } = useTranslation('training');
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const remove = useMutation({
    mutationFn: () => modelPackagesApi.remove(pkg.id),
    onSuccess: () => {
      setOpen(false);
      void qc.invalidateQueries({ queryKey: ['model-packages', pkg.workspace_id] });
      navigate(`/workspaces/${pkg.workspace_id}/model-packages`);
    },
  });
  return (
    <section className="card flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between" aria-labelledby="pkg-delete">
      <div>
        <h2 id="pkg-delete" className={H2}>
          {t('pkg.delete.title')}
        </h2>
        <p className="hint">{t('pkg.delete.hint')}</p>
      </div>
      <button
        type="button"
        className="btn-secondary"
        onClick={() => {
          remove.reset();
          setOpen(true);
        }}
      >
        <Trash2 size={14} aria-hidden /> {t('pkg.delete.button')}
      </button>
      <ConfirmDialog
        open={open}
        title={t('pkg.delete.confirmTitle', { name: pkg.name })}
        body={t('pkg.delete.confirmBody')}
        confirmLabel={t('pkg.delete.button')}
        pending={remove.isPending}
        error={remove.error ? errorMessage(remove.error) : undefined}
        onConfirm={() => remove.mutate()}
        onClose={() => setOpen(false)}
      />
    </section>
  );
}

export function ModelPackageDetail() {
  const { t } = useTranslation('training');
  const { wsId = '', packageId = '' } = useParams<{ wsId: string; packageId: string }>();
  const { canWrite } = useWorkspaceAccess(wsId);
  const pkg = useQuery({
    queryKey: ['model-package', packageId],
    queryFn: () => modelPackagesApi.get(packageId),
    enabled: !!packageId,
    refetchInterval: (q) => (q.state.data?.serving.status === 'starting' ? 3000 : false),
  });
  const jobId = pkg.data?.training_job_id ?? '';
  // The job's page lives under its project: read the job for its project id.
  const job = useQuery({
    queryKey: ['training-job', jobId],
    queryFn: () => trainingJobsApi.get(jobId),
    enabled: !!jobId,
    retry: false,
  });

  if (pkg.isLoading) return <div className="card text-sm text-ink-500">{t('states.loading', { ns: 'common' })}</div>;
  if (pkg.isError || !pkg.data) return <RetryErrorCard error={pkg.error} onRetry={() => void pkg.refetch()} />;
  const p = pkg.data;

  return (
    <div className="space-y-6">
      <PageHeader
        title={p.name}
        status={<ServingPill status={p.serving.status} />}
        meta={
          <>
            <span>{t(`pkg.flavors.${p.flavor}`)}</span>
            <span>{t(`pkg.origin.${p.origin}`)}</span>
            <span>{formatDate(p.created_at, 'date')}</span>
          </>
        }
      />

      <div className="grid gap-6 xl:grid-cols-2">
        <section className="card" aria-labelledby="pkg-overview">
          <h2 id="pkg-overview" className={H2}>
            {t('pkg.overview')}
          </h2>
          <dl className="mt-2 divide-y divide-ink-100 dark:divide-ink-800">
            <Row label={<WithHelp id="training.flavor">{t('pkg.framework')}</WithHelp>}>
              {t(`pkg.flavors.${p.flavor}`)}
              {p.framework ? (
                <span className="ml-2 font-mono text-xs text-ink-500" data-i18n-ignore>
                  {[p.framework, p.framework_version].filter(Boolean).join(' ')}
                </span>
              ) : null}
            </Row>
            <Row label={t('pkg.size')}>{formatBytes(p.size_bytes)}</Row>
            <Row label={t('pkg.checksum')}>
              <span className="block truncate font-mono text-xs" title={p.sha256} data-i18n-ignore>
                {p.sha256}
              </span>
            </Row>
            <Row label={t('pkg.gpu')}>{p.gpu ? t('pkg.yes') : t('pkg.no')}</Row>
            <Row label={t('pkg.originLabel')}>
              {t(`pkg.origin.${p.origin}`)}
              {p.training_job_id && job.data ? (
                <>
                  {' · '}
                  <Link
                    to={`/workspaces/${wsId}/projects/${job.data.project_id}/training-jobs/${p.training_job_id}`}
                    className={LINK}
                  >
                    {t('pkg.openJob')}
                  </Link>
                </>
              ) : null}
            </Row>
            <Row label={t('pkg.registry')}>
              {p.registered_model_id ? (
                <Link to={`/workspaces/${wsId}/models/${p.registered_model_id}`} className={`${LINK} inline-flex items-center gap-1`}>
                  <Boxes size={14} aria-hidden />
                  {t('pkg.registryVersion', { version: p.registered_model_version ?? EMPTY_VALUE })}
                </Link>
              ) : (
                <span className="text-ink-500">{t('pkg.notRegistered')}</span>
              )}
            </Row>
          </dl>
        </section>

        <ServingCard key={`${p.id}-${p.serving.status}`} pkg={p} canWrite={canWrite} />
      </div>

      <section className="card space-y-3" aria-labelledby="pkg-signature">
        <h2 id="pkg-signature" className={H2}>
          <WithHelp id="training.signature">{t('pkg.signature.title')}</WithHelp>
        </h2>
        {p.signature ? (
          <div className="grid gap-4 md:grid-cols-2">
            <FieldTable caption={t('pkg.signature.inputs')} fields={p.signature.inputs} />
            <FieldTable caption={t('pkg.signature.outputs')} fields={p.signature.outputs} />
          </div>
        ) : (
          <p className="hint">{t('pkg.signature.none')}</p>
        )}
      </section>

      <div className="grid gap-6 xl:grid-cols-2">
        <PredictCard pkg={p} />
        <BatchCard pkg={p} canWrite={canWrite} />
      </div>

      {p.flavor === 'onnx' && <ServerModelCard pkg={p} canWrite={canWrite} />}

      <section className="card space-y-2" aria-labelledby="pkg-files">
        <h2 id="pkg-files" className={H2}>
          {t('pkg.files.title')}
        </h2>
        <div className="overflow-x-auto table-scroll">
          <table className="w-full text-sm">
            <thead className="text-left text-xs text-ink-500 dark:text-ink-400">
              <tr>
                <th className="py-1.5 pr-3 font-medium">{t('pkg.files.path')}</th>
                <th className="py-1.5 text-right font-medium">{t('pkg.files.size')}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-ink-100 dark:divide-ink-800">
              {p.files.map((f) => (
                <tr key={f.path}>
                  <td className="break-all py-1.5 pr-3 font-mono text-xs" data-i18n-ignore>
                    {f.path}
                  </td>
                  <td className="py-1.5 text-right tabular-nums">{formatBytes(f.size)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {canWrite && <DeletePackageCard pkg={p} />}
    </div>
  );
}
