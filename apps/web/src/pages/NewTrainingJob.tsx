/**
 * /workspaces/:wsId/projects/:projectId/training-jobs/new — start a training
 * job from your own code: where the code comes from, the command, the
 * environment, the data and settings it gets, what the machines must offer,
 * and the name its model is saved under. One column; an uploaded folder is
 * sent first, then the job.
 */
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useState, type ReactNode } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useMutation, useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Plus, Trash2 } from 'lucide-react';
import { computeAgentsApi, computePoolsApi, connectionsApi, dataSourcesApi, datasetsApi, gitApi } from '@/api/endpoints';
import { trainingCodeApi, trainingJobsApi } from '@/api/training';
import { EnvironmentPicker } from '@/components/training/EnvironmentPicker';
import { PageHeader } from '@/components/ui/PageHeader';
import { HelpTip, WithHelp, type HelpId } from '@/components/ui/HelpTip';
import { PlanLimitNotice } from '@/components/PlanLimitNotice';
import { TrainingJobEstimate } from '@/components/estimate/TrainingJobEstimate';
import { AgentStatus } from '@/pages/ComputeAgents';
import { KeyValueRows } from '@/components/training/KeyValueRows';
import {
  EMPTY_FORM,
  buildTrainingJobBody,
  inputNameFrom,
  validateTrainingForm,
  type FieldError,
  type InputRow,
  type TrainingFormState,
} from '@/components/training/trainingForm.helpers';
import { settingsPath } from '@/nav/settingsSections';
import { formatBytes } from '@/i18n/format';
import type { DataSource } from '@/api/types';

const SECTION = 'card space-y-4';
const H2 = 'text-sm font-semibold text-ink-900 dark:text-ink-50';

/** One data input: a data source, which version, and the file name the code reads. */
function InputRowEditor({
  index,
  row,
  sources,
  error,
  onChange,
  onRemove,
}: {
  index: number;
  row: InputRow;
  sources: DataSource[];
  error: string | null;
  onChange: (row: InputRow) => void;
  onRemove: () => void;
}) {
  const { t } = useTranslation('training');
  const versions = useQuery({
    queryKey: ['datasets', row.dataSourceId],
    queryFn: () => datasetsApi.list(row.dataSourceId),
    enabled: !!row.dataSourceId,
  });
  return (
    <div className="space-y-2 rounded-lg border border-ink-200 p-3 dark:border-ink-800">
      <div className="grid gap-2 sm:grid-cols-3">
        <div>
          <HelpLabel htmlFor={`input-source-${index}`} help="data.dataSource">
            {t('form.inputSource')}
          </HelpLabel>
          <select
            id={`input-source-${index}`}
            className="input"
            value={row.dataSourceId}
            onChange={(e) => {
              const ds = sources.find((s) => s.id === e.target.value);
              onChange({
                dataSourceId: e.target.value,
                datasetId: '',
                name: row.name || (ds ? inputNameFrom(ds.name) : ''),
              });
            }}
          >
            <option value="">{t('form.inputPick')}</option>
            {sources.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </select>
        </div>
        <div>
          <HelpLabel htmlFor={`input-version-${index}`} help="data.version">
            {t('form.inputVersion')}
          </HelpLabel>
          <select
            id={`input-version-${index}`}
            className="input"
            value={row.datasetId}
            disabled={!row.dataSourceId}
            onChange={(e) => onChange({ ...row, datasetId: e.target.value })}
          >
            <option value="">{t('form.inputLatest')}</option>
            {(versions.data ?? []).map((d) => (
              <option key={d.id} value={d.id}>
                {t('form.inputVersionN', { n: d.version })}
              </option>
            ))}
          </select>
        </div>
        <div>
          <HelpLabel htmlFor={`input-name-${index}`} help="training.trnInputName">
            {t('form.inputName')}
          </HelpLabel>
          <div className="flex items-center gap-2">
            <input
              id={`input-name-${index}`}
              className="input min-w-0 flex-1 font-mono"
              value={row.name}
              aria-invalid={error ? true : undefined}
              onChange={(e) => onChange({ ...row, name: e.target.value })}
            />
            <button
              type="button"
              className="btn-ghost"
              aria-label={t('form.removeRow', { n: index + 1 })}
              onClick={onRemove}
            >
              <Trash2 size={14} aria-hidden />
            </button>
          </div>
        </div>
      </div>
      {error ? <p className="error">{error}</p> : null}
    </div>
  );
}

export function NewTrainingJob() {
  const { t } = useTranslation('training');
  const { wsId = '', projectId = '' } = useParams<{ wsId: string; projectId: string }>();
  const navigate = useNavigate();
  const listPath = `/workspaces/${wsId}/projects/${projectId}/training-jobs`;
  const [form, setForm] = useState<TrainingFormState>(EMPTY_FORM);
  const [tried, setTried] = useState(false);
  const set = (patch: Partial<TrainingFormState>) => setForm((f) => ({ ...f, ...patch }));

  const repos = useQuery({ queryKey: ['git-repos', wsId], queryFn: () => gitApi.list(wsId), enabled: !!wsId });
  const sources = useQuery({
    queryKey: ['data-sources', wsId],
    queryFn: () => dataSourcesApi.list(wsId),
    enabled: !!wsId,
  });
  const connections = useQuery({
    queryKey: ['connections', wsId],
    queryFn: () => connectionsApi.list(wsId),
    enabled: !!wsId,
  });
  const agents = useQuery({
    queryKey: ['compute-agents', wsId],
    queryFn: () => computeAgentsApi.list(wsId),
    enabled: !!wsId,
  });

  const pools = useQuery({
    queryKey: ['compute-overview', wsId],
    queryFn: () => computePoolsApi.overview(wsId),
    enabled: !!wsId,
  });
  const trainingPools = (pools.data?.pools ?? []).filter((p) => p.enabled && p.purposes.includes('training'));

  const errors = validateTrainingForm(form);
  const shown = (id: string): string | null => {
    const e: FieldError | undefined = tried ? errors[id] : undefined;
    return e ? t(`form.errors.${e.key}`, e.values) : null;
  };

  const submit = useMutation({
    mutationFn: async () => {
      let bundleId: string | undefined;
      if (form.sourceKind === 'upload' && form.file) {
        bundleId = (await trainingCodeApi.upload(wsId, form.file)).id;
      }
      return trainingJobsApi.create(wsId, buildTrainingJobBody(form, projectId, bundleId));
    },
    onSuccess: (job) => navigate(`${listPath}/${job.id}`),
  });

  const repoList = repos.data ?? [];
  const liveAgents = (agents.data ?? []).filter((a) => a.status !== 'revoked');
  const invalid = Object.keys(errors).length > 0;
  const toggle = (list: string[], id: string) => (list.includes(id) ? list.filter((x) => x !== id) : [...list, id]);

  const FIELD_HELP: Record<string, HelpId> = {
    name: 'training.trnJobName',
    repositoryId: 'workspace.gitRepository',
    ref: 'training.trnGitRef',
    file: 'training.trnCodeArchive',
    subdir: 'training.trnSubdir',
    environmentId: 'training.environment',
    cpu: 'training.trnCpu',
    memoryGb: 'training.trnMemory',
    gpuCount: 'training.trnGpuCount',
    gpuType: 'training.trnGpuType',
    nodes: 'training.trnNodes',
    processesPerNode: 'training.trnProcesses',
  };
  const field = (id: string, label: ReactNode, input: ReactNode, hint?: ReactNode, helpOverride?: HelpId) => {
    const help = helpOverride ?? FIELD_HELP[id];
    return (
    <div>
      <div className="flex items-center gap-1">
        <label className="field" htmlFor={id}>
          {label}
        </label>
        {help ? <HelpTip id={help} className="mb-1.5" /> : null}
      </div>
      {input}
      {hint ? <p className="hint mt-1">{hint}</p> : null}
      {shown(id) ? <p className="error">{shown(id)}</p> : null}
    </div>
    );
  };

  return (
    <div className="mx-auto max-w-2xl space-y-6">
      <PageHeader title={t('form.title')} meta={<span>{t('form.subtitle')}</span>} />
      <form
        className="space-y-5"
        noValidate
        onSubmit={(e) => {
          e.preventDefault();
          setTried(true);
          if (!invalid && !submit.isPending) submit.mutate();
        }}
      >
        <section className={SECTION} aria-labelledby="tj-code">
          <h2 id="tj-code" className={H2}>
            <WithHelp id="training.codeSource">{t('detail.source')}</WithHelp>
          </h2>
          {field(
            'name',
            t('form.name'),
            <input
              id="name"
              className="input"
              value={form.name}
              maxLength={128}
              placeholder={t('form.namePlaceholder')}
              onChange={(e) => set({ name: e.target.value })}
            />,
          )}

          <fieldset>
            <legend className="field inline-flex items-center gap-1">
              {t('form.source')}
              <HelpTip id="training.codeSource" />
            </legend>
            <div className="grid gap-2 sm:grid-cols-2">
              {(['git', 'upload'] as const).map((k) => (
                <label
                  key={k}
                  className={`flex cursor-pointer items-center gap-2 rounded-[12px] border px-3 py-2.5 text-sm ${
                    form.sourceKind === k
                      ? 'border-accent-500 bg-accent-50 dark:bg-accent-950/30'
                      : 'border-ink-200 dark:border-ink-800'
                  }`}
                >
                  <input
                    type="radio"
                    name="source-kind"
                    checked={form.sourceKind === k}
                    onChange={() => set({ sourceKind: k })}
                  />
                  {k === 'git' ? t('form.sourceGit') : t('form.sourceUpload')}
                </label>
              ))}
            </div>
          </fieldset>

          {form.sourceKind === 'git' ? (
            repos.data && repoList.length === 0 ? (
              <p className="text-sm text-ink-600 dark:text-ink-300">
                {t('form.noRepositories')}{' '}
                <Link
                  to={settingsPath(wsId, 'integrations', 'git')}
                  className="font-medium text-accent-700 hover:underline dark:text-accent-300"
                >
                  {t('form.addRepository')}
                </Link>
              </p>
            ) : (
              <div className="grid gap-3 sm:grid-cols-2">
                {field(
                  'repositoryId',
                  t('form.repository'),
                  <select
                    id="repositoryId"
                    className="input"
                    value={form.repositoryId}
                    onChange={(e) => {
                      const repo = repoList.find((r) => r.id === e.target.value);
                      set({ repositoryId: e.target.value, ref: form.ref || repo?.default_branch || '' });
                    }}
                  >
                    <option value="">{t('form.repositoryPick')}</option>
                    {repoList.map((r) => (
                      <option key={r.id} value={r.id}>
                        {r.url}
                      </option>
                    ))}
                  </select>,
                )}
                {field(
                  'ref',
                  t('form.ref'),
                  <input
                    id="ref"
                    className="input font-mono"
                    value={form.ref}
                    onChange={(e) => set({ ref: e.target.value })}
                  />,
                )}
              </div>
            )
          ) : (
            field(
              'file',
              t('form.file'),
              <input
                id="file"
                type="file"
                className="input"
                accept=".zip,.tar.gz,.tgz,application/zip,application/gzip"
                onChange={(e) => set({ file: e.target.files?.[0] ?? null })}
              />,
              form.file
                ? t('form.fileChosen', { name: form.file.name, size: formatBytes(form.file.size) })
                : t('form.fileHint'),
            )
          )}
          {field(
            'subdir',
            t('form.subdir'),
            <input
              id="subdir"
              className="input font-mono"
              value={form.subdir}
              placeholder={t('form.subdirPlaceholder')}
              onChange={(e) => set({ subdir: e.target.value })}
            />,
          )}
          {field(
            'command',
            t('form.command'),
            <input
              id="command"
              className="input font-mono"
              value={form.command}
              placeholder={t('form.commandPlaceholder')}
              onChange={(e) => set({ command: e.target.value })}
            />,
            t('form.commandHint'),
            'training.command',
          )}
          {field(
            'environmentId',
            t('form.environment'),
            <EnvironmentPicker
              wsId={wsId}
              id="environmentId"
              value={form.environmentId}
              onChange={(environmentId) => set({ environmentId })}
              emptyLabel={t('form.environmentNone')}
            />,
            <Link
              to={settingsPath(wsId, 'environments')}
              className="font-medium text-accent-700 hover:underline dark:text-accent-300"
            >
              {t('form.manageEnvironments')}
            </Link>,
            'training.environment',
          )}
        </section>

        <section className={SECTION} aria-labelledby="tj-data">
          <h2 id="tj-data" className={H2}>
            <WithHelp id="training.inputs">{t('form.inputs')}</WithHelp>
          </h2>
          <p className="hint -mt-2">{t('form.inputsHint')}</p>
          {form.inputs.map((row, i) => (
            <InputRowEditor
              key={i}
              index={i}
              row={row}
              sources={sources.data ?? []}
              error={shown(`inputs.${i}`)}
              onChange={(next) => set({ inputs: form.inputs.map((r, j) => (j === i ? next : r)) })}
              onRemove={() => set({ inputs: form.inputs.filter((_, j) => j !== i) })}
            />
          ))}
          <button
            type="button"
            className="btn-secondary text-xs"
            onClick={() => set({ inputs: [...form.inputs, { name: '', dataSourceId: '', datasetId: '' }] })}
          >
            <Plus size={13} aria-hidden /> {t('form.addInput')}
          </button>

          <KeyValueRows
            idPrefix="hp"
            legend={<WithHelp id="training.hyperparameters">{t('form.hyperparameters')}</WithHelp>}
            hint={t('form.hyperHint')}
            rows={form.hyperparameters}
            onChange={(rows) => set({ hyperparameters: rows })}
            errorFor={(i) => shown(`hyperparameters.${i}`)}
          />
          <KeyValueRows
            idPrefix="env"
            legend={<WithHelp id="training.envVars">{t('form.envVars')}</WithHelp>}
            hint={t('form.envHint')}
            rows={form.envVars}
            onChange={(rows) => set({ envVars: rows })}
            errorFor={(i) => shown(`envVars.${i}`)}
          />

          <fieldset>
            <legend className="field">
              <WithHelp id="training.connections">{t('form.connections')}</WithHelp>
            </legend>
            <p className="hint mb-2">{t('form.connectionsHint')}</p>
            {connections.data && connections.data.length === 0 ? (
              <p className="text-sm text-ink-500">{t('form.noConnections')}</p>
            ) : (
              <div className="grid gap-1.5 sm:grid-cols-2">
                {(connections.data ?? []).map((c) => (
                  <label key={c.id} className="flex items-center gap-2 text-sm text-ink-800 dark:text-ink-100">
                    <input
                      type="checkbox"
                      checked={form.connectionIds.includes(c.id)}
                      onChange={() => set({ connectionIds: toggle(form.connectionIds, c.id) })}
                    />
                    <span className="truncate">{c.name}</span>
                  </label>
                ))}
              </div>
            )}
          </fieldset>
        </section>

        <section className={SECTION} aria-labelledby="tj-resources">
          <h2 id="tj-resources" className={H2}>
            <WithHelp id="training.resources">{t('form.resources')}</WithHelp>
          </h2>
          <div className="grid gap-3 sm:grid-cols-2">
            {field(
              'cpu',
              t('form.cpu'),
              <input
                id="cpu"
                className="input"
                inputMode="numeric"
                value={form.cpu}
                placeholder={t('form.anyValue')}
                onChange={(e) => set({ cpu: e.target.value })}
              />,
            )}
            {field(
              'memoryGb',
              t('form.memory'),
              <input
                id="memoryGb"
                className="input"
                inputMode="decimal"
                value={form.memoryGb}
                placeholder={t('form.anyValue')}
                onChange={(e) => set({ memoryGb: e.target.value })}
              />,
            )}
            {field(
              'gpuCount',
              t('form.gpuCount'),
              <input
                id="gpuCount"
                className="input"
                inputMode="numeric"
                value={form.gpuCount}
                onChange={(e) => set({ gpuCount: e.target.value })}
              />,
            )}
            {field(
              'gpuType',
              t('form.gpuType'),
              <input
                id="gpuType"
                className="input"
                value={form.gpuType}
                placeholder={t('form.gpuTypePlaceholder')}
                onChange={(e) => set({ gpuType: e.target.value })}
              />,
            )}
          </div>

          <fieldset className="space-y-2">
            <legend className="field">
              <WithHelp id="training.distributed">{t('form.distribution')}</WithHelp>
            </legend>
            <div className="grid gap-2 sm:grid-cols-2">
              {(['none', 'torchrun'] as const).map((k) => (
                <label
                  key={k}
                  className={`flex cursor-pointer items-center gap-2 rounded-[12px] border px-3 py-2.5 text-sm ${
                    form.distribution === k
                      ? 'border-accent-500 bg-accent-50 dark:bg-accent-950/30'
                      : 'border-ink-200 dark:border-ink-800'
                  }`}
                >
                  <input
                    type="radio"
                    name="distribution"
                    checked={form.distribution === k}
                    onChange={() => set({ distribution: k })}
                  />
                  {k === 'none' ? t('form.distNone') : t('form.distTorchrun')}
                </label>
              ))}
            </div>
            {form.distribution === 'torchrun' && (
              <>
                <div className="grid gap-3 sm:grid-cols-2">
                  {field(
                    'nodes',
                    t('form.nodes'),
                    <input
                      id="nodes"
                      className="input"
                      inputMode="numeric"
                      value={form.nodes}
                      onChange={(e) => set({ nodes: e.target.value })}
                    />,
                  )}
                  {field(
                    'processesPerNode',
                    t('form.processes'),
                    <input
                      id="processesPerNode"
                      className="input"
                      inputMode="numeric"
                      value={form.processesPerNode}
                      onChange={(e) => set({ processesPerNode: e.target.value })}
                    />,
                  )}
                </div>
                <p className="hint">{t('form.distHint')}</p>
              </>
            )}
          </fieldset>

          {trainingPools.length > 0 && (
            <fieldset className="space-y-2">
              <legend className="field">
                <WithHelp id="workspace.computePools">{t('form.computePool')}</WithHelp>
              </legend>
              <select
                id="poolId"
                aria-label={t('form.computePool')}
                className="input"
                value={form.poolId}
                onChange={(e) => set({ poolId: e.target.value, checkpoint: !!trainingPools.find((p) => p.id === e.target.value)?.spot })}
              >
                <option value="">{t('form.computePoolNone')}</option>
                {trainingPools.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
              {form.poolId && (
                <div className="grid gap-3 sm:grid-cols-2">
                  <div>
                    <label className="field" htmlFor="spot">
                      <WithHelp id="workspace.poolSpot">{t('form.spot')}</WithHelp>
                    </label>
                    <select
                      id="spot"
                      className="input"
                      value={form.spot}
                      onChange={(e) => set({ spot: e.target.value as TrainingFormState['spot'] })}
                    >
                      {(['never', 'prefer', 'require'] as const).map((k) => (
                        <option key={k} value={k}>
                          {t(`form.spotMode.${k}`)}
                        </option>
                      ))}
                    </select>
                  </div>
                  <label className="mt-6 inline-flex items-center gap-2 text-sm">
                    <input type="checkbox" checked={form.checkpoint} onChange={(e) => set({ checkpoint: e.target.checked })} />
                    {t('form.checkpoint')}
                  </label>
                </div>
              )}
              {form.poolId && <p className="hint">{t('form.checkpointHint')}</p>}
            </fieldset>
          )}

          {!form.poolId && (
          <fieldset>
            <legend className="field">
              <WithHelp id="training.agentPins">{t('form.agents')}</WithHelp>
            </legend>
            {agents.data && liveAgents.length === 0 ? (
              <p className="text-sm text-ink-500">
                {t('form.noAgents')}{' '}
                <Link
                  to={settingsPath(wsId, 'compute')}
                  className="font-medium text-accent-700 hover:underline dark:text-accent-300"
                >
                  {t('form.addAgent')}
                </Link>
              </p>
            ) : (
              <>
                <p className="hint mb-2">{t('form.agentsHint')}</p>
                <div className="grid gap-1.5 sm:grid-cols-2">
                  {liveAgents.map((a) => (
                    <label key={a.id} className="flex items-center gap-2 text-sm text-ink-800 dark:text-ink-100">
                      <input
                        type="checkbox"
                        checked={form.agentIds.includes(a.id)}
                        onChange={() => set({ agentIds: toggle(form.agentIds, a.id) })}
                      />
                      <span className="truncate">{a.name}</span>
                      <AgentStatus status={a.status} />
                    </label>
                  ))}
                </div>
              </>
            )}
          </fieldset>
          )}
        </section>

        <section className={SECTION} aria-labelledby="tj-limits">
          <h2 id="tj-limits" className={H2}>
            <WithHelp id="training.trnLimits">{t('form.limits')}</WithHelp>
          </h2>
          <div className="grid gap-3 sm:grid-cols-2">
            {field(
              'maxRetries',
              t('form.retries'),
              <input
                id="maxRetries"
                className="input"
                inputMode="numeric"
                value={form.maxRetries}
                onChange={(e) => set({ maxRetries: e.target.value })}
              />,
              undefined,
              'training.retries',
            )}
            {field(
              'timeoutMinutes',
              t('form.timeout'),
              <input
                id="timeoutMinutes"
                className="input"
                inputMode="numeric"
                value={form.timeoutMinutes}
                onChange={(e) => set({ timeoutMinutes: e.target.value })}
              />,
              undefined,
              'training.timeout',
            )}
          </div>
          {field(
            'registerName',
            t('form.register'),
            <input
              id="registerName"
              className="input"
              value={form.registerName}
              maxLength={128}
              placeholder={t('form.registerPlaceholder')}
              onChange={(e) => set({ registerName: e.target.value })}
            />,
            t('form.registerHint'),
            'training.registerAs',
          )}
        </section>

        <TrainingJobEstimate
          workspaceId={wsId}
          nodes={form.distribution === 'none' ? '1' : form.nodes}
          gpuCount={form.gpuCount}
          cpu={form.cpu}
          memoryGb={form.memoryGb}
          timeoutMinutes={form.timeoutMinutes}
        />

        {tried && invalid ? (
          <p role="alert" className="error">
            {t('form.errors.fix')}
          </p>
        ) : null}
        {submit.error ? <PlanLimitNotice error={submit.error} workspaceId={wsId} /> : null}

        <div className="flex flex-wrap items-center justify-end gap-2">
          <Link to={listPath} className="btn-ghost">
            {t('form.cancel')}
          </Link>
          <button type="submit" className="btn-primary" disabled={submit.isPending}>
            {submit.isPending
              ? form.sourceKind === 'upload'
                ? t('form.uploading')
                : t('form.submitting')
              : t('form.submit')}
          </button>
        </div>
      </form>
    </div>
  );
}
