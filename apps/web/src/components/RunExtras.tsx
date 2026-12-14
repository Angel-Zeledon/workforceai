/** Dialogs and sections of a run that both the run page and the pipeline's Results step use. */
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useId, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { Trans, useTranslation } from 'react-i18next';
import { pipelinesApi, runsApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import type { Pipeline } from '@/api/types';
import { DeployFromPipelineDialog } from '@/components/DeployFromPipelineDialog';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { WithHelp } from '@/components/ui/HelpTip';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { formatInteger } from '@/i18n/format';

// ─── Register the best model (pipeline + model registry version) ──

export function RegisterBestDialog({
  runId,
  trialId,
  open,
  onClose,
}: {
  runId: string;
  trialId: string;
  open: boolean;
  onClose: () => void;
}) {
  const { t } = useTranslation('runs');
  const qc = useQueryClient();
  const id = useId();
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const register = useMutation({
    mutationFn: () =>
      runsApi.trialPromote(runId, trialId, {
        name: name.trim(),
        description: description.trim() || undefined,
      }),
    onSuccess: () => {
      setName('');
      setDescription('');
      onClose();
      void qc.invalidateQueries({ queryKey: ['runs', runId, 'trials'] });
      void qc.invalidateQueries({ queryKey: ['pipelines'] });
    },
  });
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={t('runPage.registerTitle')}
      description={t('trialDetail.promoteDescription')}
    >
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (name.trim()) register.mutate();
        }}
      >
        <div>
          <HelpLabel htmlFor={`${id}-name`} help="runs.registryModelName">
            {t('fields.name', { ns: 'common' })}
          </HelpLabel>
          <input
            id={`${id}-name`}
            className="input"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder={t('trialDetail.promoteNamePlaceholder')}
            required
          />
        </div>
        <div>
          <HelpLabel htmlFor={`${id}-desc`} help="runs.registryDescription">
            {t('trialDetail.descriptionOptional')}
          </HelpLabel>
          <textarea
            id={`${id}-desc`}
            className="input"
            rows={2}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
          />
        </div>
        {register.error && <p className="error">{errorMessage(register.error)}</p>}
        <div className="flex items-center justify-end gap-2 pt-2">
          <Button onClick={onClose} data-dialog-close>
            {t('actions.cancel', { ns: 'common' })}
          </Button>
          <Button type="submit" variant="primary" disabled={!name.trim() || register.isPending}>
            {register.isPending ? t('modelCard.promoting') : t('runPage.registerSubmit')}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

// ─── Promoted pipelines for this run ─────────────────────────────

export function PromotedPipelinesSection({ runId, workspaceId }: { runId: string; workspaceId: string }) {
  const { t } = useTranslation('runs');
  const list = useQuery({
    queryKey: ['pipelines', 'by-workspace', workspaceId],
    queryFn: () => pipelinesApi.list(workspaceId),
    enabled: !!workspaceId,
    staleTime: 30_000,
  });
  const fromThisRun = (list.data ?? []).filter((p) => p.origin_run_id === runId);

  const [deployTarget, setDeployTarget] = useState<Pipeline | null>(null);
  const { canWrite } = useWorkspaceAccess(workspaceId);

  if (list.isPending) return null;
  if (fromThisRun.length === 0) {
    return (
      <section>
        <h2 className="h-section mb-3">
          <WithHelp id="runs.promoted">{t('runDetail.tabs.promoted')}</WithHelp>
        </h2>
        <div className="rounded-xl border border-dashed border-ink-300 dark:border-ink-700 px-6 py-8 text-center">
          <p className="text-sm text-ink-500 dark:text-ink-400">
            <Trans t={t} i18nKey="runDetail.promotedEmpty" components={{ b: <span className="font-medium" /> }} />
          </p>
        </div>
      </section>
    );
  }

  // Each Pipeline (session-56+) carries the registered_model_id of its
  // matching RegisteredModel — link there directly. Pre-session-56 rows
  // (no registry mirror) fall back to the workspace registry list.
  const registryHref = (p: Pipeline) =>
    p.registered_model_id
      ? `/workspaces/${workspaceId}/models/${p.registered_model_id}`
      : `/workspaces/${workspaceId}/models`;

  return (
    <section>
      <div className="flex items-baseline justify-between mb-3 gap-2 flex-wrap">
        <h2 className="h-section">
          <WithHelp id="runs.promoted">{t('runDetail.tabs.promoted')}</WithHelp>{' '}
          <span className="text-ink-500 dark:text-ink-400 font-normal">({formatInteger(fromThisRun.length)})</span>
        </h2>
      </div>
      <ul className="rounded-xl bg-white dark:bg-ink-900 border border-ink-200 dark:border-ink-800 shadow-soft-1 divide-y divide-ink-100 dark:divide-ink-800">
        {fromThisRun.map((p) => (
          <li key={p.id} className="px-4 py-3 flex items-center justify-between gap-3 flex-wrap">
            <div className="min-w-0 flex items-center gap-3">
              <span className="pill-accent">{t('runDetail.version', { version: p.version })}</span>
              <div className="min-w-0">
                <Link
                  to={registryHref(p)}
                  className="text-sm font-medium text-ink-900 dark:text-ink-50 hover:underline truncate"
                >
                  {p.name}
                </Link>
                {p.model_id && (
                  <span className="ml-2 text-xs text-ink-500 dark:text-ink-400 font-mono">{p.model_id}</span>
                )}
                {p.description && (
                  <p className="text-xs text-ink-500 dark:text-ink-400 mt-0.5 truncate">{p.description}</p>
                )}
              </div>
            </div>
            <div className="flex items-center gap-2 shrink-0">
              <Link to={registryHref(p)} className="btn-ghost text-xs">
                {t('runDetail.openInRegistry')}
              </Link>
              {canWrite && (
                <button type="button" className="btn-primary text-sm" onClick={() => setDeployTarget(p)}>
                  {t('runDetail.deploy')}
                </button>
              )}
            </div>
          </li>
        ))}
      </ul>
      {deployTarget && (
        <DeployFromPipelineDialog
          open
          onClose={() => setDeployTarget(null)}
          pipelineId={deployTarget.id}
          pipelineName={deployTarget.name}
          workspaceId={deployTarget.workspace_id}
        />
      )}
    </section>
  );
}
