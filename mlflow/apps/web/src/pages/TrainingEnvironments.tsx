/**
 * Workspace settings > Environments: the packages (pip / conda) or container
 * image training jobs run in. Grouped by name, newest version first. Saving a
 * new spec under a name makes the next version; saving the same spec again
 * returns the existing version. A version can be archived (not deleted), so
 * the jobs that used it keep their record.
 */
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { Archive, ChevronDown, ChevronRight, Layers, Plus } from 'lucide-react';
import { errorMessage } from '@/api/client';
import {
  ENVIRONMENT_KINDS,
  trainingEnvironmentsApi,
  type EnvironmentKind,
  type TrainingEnvironment,
} from '@/api/training';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { PlanLimitNotice } from '@/components/PlanLimitNotice';
import { CodeBox } from '@/components/ui/CodeBox';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { formatDate } from '@/i18n/format';
import { groupEnvironments } from '@/components/training/training.helpers';
import { EnvironmentBuilds } from '@/components/training/EnvironmentBuilds';
import { RegistryPanel } from '@/components/training/RegistryPanel';
import { ErrorBanner } from '@/components/ui/ErrorBanner';

interface Draft {
  name: string;
  kind: EnvironmentKind;
  spec: string;
  python: string;
  gpu: boolean;
  description: string;
}

const EMPTY_DRAFT: Draft = { name: '', kind: 'pip', spec: '', python: '', gpu: false, description: '' };

function NewVersionForm({
  wsId,
  initialName,
  known,
  onDone,
  onCancel,
}: {
  wsId: string;
  initialName: string;
  known: readonly TrainingEnvironment[];
  onDone: (message: string) => void;
  onCancel: () => void;
}) {
  const { t } = useTranslation('training');
  const qc = useQueryClient();
  const [d, setD] = useState<Draft>({ ...EMPTY_DRAFT, name: initialName });
  const [tried, setTried] = useState(false);
  const set = (patch: Partial<Draft>) => setD((x) => ({ ...x, ...patch }));
  const nameError = tried && !d.name.trim() ? t('env.errors.name') : null;
  const specError = tried && !d.spec.trim() ? t('env.errors.spec') : null;

  const create = useMutation({
    mutationFn: () =>
      trainingEnvironmentsApi.create(wsId, {
        name: d.name.trim(),
        kind: d.kind,
        spec: d.spec,
        python_version: d.python.trim() || undefined,
        gpu: d.gpu,
        description: d.description.trim() || undefined,
      }),
    onSuccess: (env) => {
      void qc.invalidateQueries({ queryKey: ['training-environments', wsId] });
      onDone(
        known.some((k) => k.id === env.id)
          ? t('env.sameSpec', { version: env.version })
          : t('env.created', { name: env.name, version: env.version }),
      );
    },
  });

  return (
    <form
      className="card space-y-4"
      aria-labelledby="env-form-title"
      noValidate
      onSubmit={(e) => {
        e.preventDefault();
        setTried(true);
        if (d.name.trim() && d.spec.trim() && !create.isPending) create.mutate();
      }}
    >
      <h3 id="env-form-title" className="text-sm font-semibold text-ink-900 dark:text-ink-50">
        {t('env.formTitle')}
      </h3>
      <div className="grid gap-3 sm:grid-cols-2">
        <div>
          <HelpLabel htmlFor="env-name" help="training.trnEnvName">
            {t('env.name')}
          </HelpLabel>
          <input
            id="env-name"
            className="input"
            value={d.name}
            maxLength={128}
            placeholder={t('env.namePlaceholder')}
            aria-invalid={nameError ? true : undefined}
            onChange={(e) => set({ name: e.target.value })}
          />
          {nameError ? <p className="error">{nameError}</p> : null}
        </div>
        <div>
          <div className="flex items-center gap-1">
            <label className="field" htmlFor="env-kind">
              {t('env.kind')}
            </label>
            <HelpTip id="training.environmentKind" className="mb-1.5" />
          </div>
          <select
            id="env-kind"
            className="input"
            value={d.kind}
            onChange={(e) => set({ kind: e.target.value as EnvironmentKind })}
          >
            {ENVIRONMENT_KINDS.map((k) => (
              <option key={k} value={k}>
                {t(`env.kinds.${k}`)}
              </option>
            ))}
          </select>
        </div>
      </div>
      <div>
        <HelpLabel htmlFor="env-spec" help="training.trnEnvSpec">
          {t(`env.spec.${d.kind}`)}
        </HelpLabel>
        {d.kind === 'image' ? (
          <input
            id="env-spec"
            className="input font-mono"
            value={d.spec}
            placeholder={t('env.specPlaceholder.image')}
            aria-invalid={specError ? true : undefined}
            onChange={(e) => set({ spec: e.target.value })}
          />
        ) : (
          <textarea
            id="env-spec"
            className="input min-h-[8rem] font-mono"
            value={d.spec}
            spellCheck={false}
            placeholder={t(`env.specPlaceholder.${d.kind}`)}
            aria-invalid={specError ? true : undefined}
            onChange={(e) => set({ spec: e.target.value })}
          />
        )}
        {specError ? <p className="error">{specError}</p> : null}
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        <div>
          <HelpLabel htmlFor="env-python" help="training.trnEnvPython">
            {t('env.python')}
          </HelpLabel>
          <input
            id="env-python"
            className="input"
            value={d.python}
            placeholder={t('env.pythonPlaceholder')}
            onChange={(e) => set({ python: e.target.value })}
          />
        </div>
        <span className="inline-flex items-center gap-1.5"><label className="flex items-center gap-2 self-end pb-2 text-sm text-ink-800 dark:text-ink-100">
          <input type="checkbox" checked={d.gpu} onChange={(e) => set({ gpu: e.target.checked })} />
          {t('env.gpu')}
        </label><HelpTip id="training.trnEnvGpu" /></span>
      </div>
      <div>
        <HelpLabel htmlFor="env-description" help="training.trnEnvDescription">
          {t('env.description')}
        </HelpLabel>
        <input
          id="env-description"
          className="input"
          value={d.description}
          maxLength={500}
          onChange={(e) => set({ description: e.target.value })}
        />
      </div>
      {create.error ? <PlanLimitNotice error={create.error} workspaceId={wsId} /> : null}
      <div className="flex justify-end gap-2">
        <button type="button" className="btn-ghost" onClick={onCancel}>
          {t('env.cancel')}
        </button>
        <button type="submit" className="btn-primary" disabled={create.isPending}>
          {create.isPending ? t('env.creating') : t('env.create')}
        </button>
      </div>
    </form>
  );
}

function VersionRow({
  env,
  canWrite,
  onArchive,
}: {
  env: TrainingEnvironment;
  canWrite: boolean;
  onArchive: (env: TrainingEnvironment) => void;
}) {
  const { t } = useTranslation('training');
  const [open, setOpen] = useState(false);
  return (
    <li className="py-2.5">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex min-w-0 flex-wrap items-center gap-x-2.5 gap-y-1 text-sm">
          <button
            type="button"
            className="inline-flex items-center gap-1 font-medium text-ink-900 hover:underline dark:text-ink-50"
            aria-expanded={open}
            aria-label={open ? t('env.hideSpec', { version: env.version }) : t('env.showSpec', { version: env.version })}
            onClick={() => setOpen((o) => !o)}
          >
            {open ? <ChevronDown size={14} aria-hidden /> : <ChevronRight size={14} aria-hidden />}
            {t('env.version', { version: env.version })}
          </button>
          <span className="pill-neutral">{t(`env.kinds.${env.kind}`)}</span>
          {env.gpu && <span className="pill-accent">{t('env.gpuBadge')}</span>}
          {env.archived_at && <span className="pill-warn">{t('env.archivedBadge')}</span>}
          {env.python_version ? (
            <span className="font-mono text-xs text-ink-500" data-i18n-ignore>
              py{env.python_version}
            </span>
          ) : null}
          <span className="text-xs text-ink-500">{formatDate(env.created_at, 'date')}</span>
          {env.jobs_using > 0 && (
            <span className="text-xs text-ink-500">{t('env.inUse', { count: env.jobs_using })}</span>
          )}
        </div>
        {canWrite && !env.archived_at && (
          <button type="button" className="btn-ghost shrink-0 self-start text-xs sm:self-auto" onClick={() => onArchive(env)}>
            <Archive size={13} aria-hidden /> {t('env.archive')}
          </button>
        )}
      </div>
      {env.description ? <p className="hint mt-1 pl-5">{env.description}</p> : null}
      {open && (
        <>
          <CodeBox raw className="mt-2 max-h-64 overflow-auto whitespace-pre-wrap">
            {env.spec}
          </CodeBox>
          <EnvironmentBuilds environmentId={env.id} />
        </>
      )}
    </li>
  );
}

export function TrainingEnvironments() {
  const { t } = useTranslation('training');
  const { wsId = '' } = useParams<{ wsId: string }>();
  const qc = useQueryClient();
  const { canWrite, isAdmin } = useWorkspaceAccess(wsId);
  const [showArchived, setShowArchived] = useState(false);
  const [formFor, setFormFor] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [archiveTarget, setArchiveTarget] = useState<TrainingEnvironment | null>(null);

  const envs = useQuery({
    queryKey: ['training-environments', wsId, showArchived],
    queryFn: () => trainingEnvironmentsApi.list(wsId, showArchived),
    enabled: !!wsId,
  });
  const archive = useMutation({
    mutationFn: (id: string) => trainingEnvironmentsApi.archive(id),
    onSuccess: () => {
      setArchiveTarget(null);
      void qc.invalidateQueries({ queryKey: ['training-environments', wsId] });
    },
  });
  const groups = groupEnvironments(envs.data ?? []);

  return (
    <div className="space-y-5" data-testid="training-environments">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <h2 className="text-base font-semibold text-ink-900 dark:text-ink-50">
            <WithHelp id="training.environment">{t('env.title')}</WithHelp>
          </h2>
          <p className="hint mt-1 max-w-2xl">{t('env.subtitle')}</p>
        </div>
        {canWrite && formFor === null && (
          <button
            type="button"
            className="btn-primary shrink-0"
            onClick={() => {
              setNotice(null);
              setFormFor('');
            }}
          >
            <Plus size={14} aria-hidden /> {t('env.new')}
          </button>
        )}
      </div>

      {notice && (
        <p role="status" className="text-sm text-success-700 dark:text-success-400">
          {notice}
        </p>
      )}
      {formFor !== null && (
        <NewVersionForm
          key={formFor}
          wsId={wsId}
          initialName={formFor}
          known={envs.data ?? []}
          onCancel={() => setFormFor(null)}
          onDone={(m) => {
            setFormFor(null);
            setNotice(m);
          }}
        />
      )}

      <span className="inline-flex items-center gap-1.5"><label className="flex items-center gap-2 text-sm text-ink-700 dark:text-ink-300">
        <input type="checkbox" checked={showArchived} onChange={(e) => setShowArchived(e.target.checked)} />
        {t('env.showArchived')}
      </label><HelpTip id="training.trnShowArchived" /></span>

      <section aria-label={t('env.listLabel')} className="space-y-3">
        {envs.isLoading && <p className="hint">{t('states.loading', { ns: 'common' })}</p>}
        {envs.error && <ErrorBanner error={envs.error} />}
        {envs.data && groups.length === 0 && (
          <div className="card flex items-center gap-2 text-sm text-ink-500">
            <Layers size={16} aria-hidden /> {t('env.empty')}
          </div>
        )}
        {groups.map(([name, versions]) => (
          <article key={name} className="card space-y-1" aria-label={name}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="flex items-center gap-2 font-medium text-ink-900 dark:text-ink-50">
                <Layers size={15} aria-hidden className="text-ink-500" />
                {name}
                <span className="text-xs font-normal text-ink-500">
                  <WithHelp id="training.environmentVersion">{t('env.versions', { count: versions.length })}</WithHelp>
                </span>
              </h3>
              {canWrite && formFor === null && (
                <button
                  type="button"
                  className="btn-secondary text-xs"
                  onClick={() => {
                    setNotice(null);
                    setFormFor(name);
                  }}
                >
                  <Plus size={13} aria-hidden /> {t('env.new')}
                </button>
              )}
            </div>
            <ul className="divide-y divide-ink-100 dark:divide-ink-800">
              {versions.map((v) => (
                <VersionRow
                  key={v.id}
                  env={v}
                  canWrite={canWrite}
                  onArchive={(env) => {
                    archive.reset();
                    setArchiveTarget(env);
                  }}
                />
              ))}
            </ul>
          </article>
        ))}
      </section>

      <RegistryPanel wsId={wsId} canAdmin={isAdmin} />

      <ConfirmDialog
        open={!!archiveTarget}
        title={t('env.archiveTitle')}
        body={t('env.archiveBody', { name: archiveTarget?.name ?? '', version: archiveTarget?.version ?? '' })}
        confirmLabel={t('env.archive')}
        pending={archive.isPending}
        error={archive.error ? errorMessage(archive.error) : undefined}
        onConfirm={() => archiveTarget && archive.mutate(archiveTarget.id)}
        onClose={() => setArchiveTarget(null)}
      />
    </div>
  );
}
