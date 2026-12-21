/**
 * /workspaces/:wsId/models/:modelId — Phase 7 version history.
 *
 * Lists every RegisteredModelVersion sorted by version desc.
 * Per-row: status pill (staging / production / archived), metrics
 * digest, promote-to-production button, rollback button. The
 * production version is highlighted; only one production version
 * exists at a time (the API enforces it).
 *
 * Read-only workspace roles see no actions. Rollback puts a version in
 * production without an approval, so only workspace admins see it; everyone
 * else requests a promotion.
 */

import { HelpLabel } from '@/components/ui/HelpLabel';
import { useEffect, useState } from 'react';
import { Trans, useTranslation } from 'react-i18next';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { LineageToggle } from '@/components/lineage/LineageToggle';
import { PushToHubDialog } from '@/components/integrations/PushToHubDialog';
import { pushBlockedByLicense } from '@/components/integrations/integrations.helpers';
import { Dialog } from '@/components/Dialog';
import { errorMessage } from '@/api/client';
import { parseApiError } from '@/api/errors';
import { deploymentsApi, governanceApi, registryApi } from '@/api/endpoints';
import type {
  Deployment,
  RegisteredModelVersion,
  RegisteredModelVersionStatus,
} from '@/api/types';
import { Rocket, ShieldCheck } from 'lucide-react';
import { Button } from '@/components/ui/Button';
import { ModelDownloadButton } from '@/components/ModelDownload';
import { CommentsPanel } from '@/components/CommentsPanel';
import { AliasesCard } from '@/components/govern2/AliasesCard';
import { TransfersCard } from '@/components/govern2/TransfersCard';
import { CiLinksCard } from '@/components/govern2/CiLinksCard';
import { PageHeader } from '@/components/ui/PageHeader';
import { OverflowMenu, type MenuEntry } from '@/components/ui/OverflowMenu';
import { modelSummary } from '@/components/deploy/modelIdentity';
import { statusLabel } from '@/components/deploy/deploymentStatus';
import { formatDateTime, formatDecimal } from '@/i18n/format';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { StatusChip, type ChipTone } from '@/components/deploy/StatusChip';
import { WithHelp } from '@/components/ui/HelpTip';
import { ErrorBanner } from '@/components/ui/ErrorBanner';

// Mirrors services/api/pycaret_server/api/deployments.py:_SLUG_RE.
const SLUG_RE = /^[a-z0-9][a-z0-9-]{1,62}[a-z0-9]$/;

const STATUS_TONE: Record<RegisteredModelVersionStatus, ChipTone> = {
  staging: 'accent',
  production: 'success',
  archived: 'neutral',
};

const STATUS_KEY = {
  staging: 'modelDetail.status.staging',
  production: 'modelDetail.status.production',
  archived: 'modelDetail.status.archived',
} as const satisfies Record<RegisteredModelVersionStatus, string>;

const SLUG_PATTERN = '[a-z0-9][a-z0-9-]{1,62}[a-z0-9]';

export function RegisteredModelDetail() {
  const { wsId = '', modelId = '' } = useParams<{
    wsId: string;
    modelId: string;
  }>();
  const { t } = useTranslation('models');
  const qc = useQueryClient();
  const { canWrite, isAdmin } = useWorkspaceAccess(wsId);

  const model = useQuery({
    queryKey: ['registered-models', 'detail', modelId],
    queryFn: () => registryApi.get(modelId),
    enabled: !!modelId,
  });
  const versions = useQuery({
    queryKey: ['registered-models', 'versions', modelId],
    queryFn: () => registryApi.versions(modelId),
    enabled: !!modelId,
  });

  // All workspace deployments — we filter by registered_model_id below so
  // the user can see which versions are live without leaving the page.
  // (Mirrors the inline "Deployments" panel the old PipelineDetail had,
  // now folded into the Model Registry as part of the session-56 UI merge.)
  const deployments = useQuery({
    queryKey: ['deployments', 'by-workspace', wsId],
    queryFn: () => deploymentsApi.list(wsId),
    enabled: !!wsId,
  });
  const modelDeployments: Deployment[] = (deployments.data ?? []).filter(
    (d) => d.registered_model_id === modelId,
  );
  const deploymentsByVersion = new Map<string, Deployment[]>();
  for (const d of modelDeployments) {
    if (!d.registered_model_version_id) continue;
    const arr = deploymentsByVersion.get(d.registered_model_version_id) ?? [];
    arr.push(d);
    deploymentsByVersion.set(d.registered_model_version_id, arr);
  }

  const [deployingVersion, setDeployingVersion] =
    useState<RegisteredModelVersion | null>(null);
  const [pushingVersion, setPushingVersion] = useState<RegisteredModelVersion | null>(null);

  const setStatus = useMutation({
    mutationFn: ({
      versionId,
      status,
      noCurrent,
    }: {
      versionId: string;
      status: RegisteredModelVersionStatus;
      noCurrent?: boolean;
    }) =>
      registryApi.setStatus(modelId, versionId, {
        status,
        set_current: status === 'production',
        ...(noCurrent ? { no_current: true } : {}),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['registered-models', 'versions', modelId] });
      qc.invalidateQueries({ queryKey: ['registered-models', 'detail', modelId] });
    },
  });

  const rollback = useMutation({
    mutationFn: (versionId: string) => registryApi.rollback(modelId, versionId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['registered-models', 'versions', modelId] });
      qc.invalidateQueries({ queryKey: ['registered-models', 'detail', modelId] });
    },
  });

  // Phase 12: gated promote-to-production via an ApprovalWorkflow.
  // The request starts pending with no signatures; a workspace admin other
  // than the requester approves it in the Approvals inbox, then Execute.
  const nav = useNavigate();
  const [requestedFor, setRequestedFor] = useState<{
    versionId: string;
    approvalId: string;
    status: string;
    required: number;
    signatures: number;
  } | null>(null);
  const requestPromotion = useMutation({
    mutationFn: (versionId: string) =>
      registryApi.requestPromotion(modelId, versionId).then((res) => ({
        versionId,
        ...res,
      })),
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ['approvals', wsId] });
      setRequestedFor({
        versionId: res.versionId,
        approvalId: res.id,
        status: res.status,
        required: res.required_approvals,
        signatures: (res.approvals ?? []).length,
      });
    },
  });
  const executeApproval = useMutation({
    mutationFn: (approvalId: string) => governanceApi.execute(approvalId),
    onSuccess: () => {
      setRequestedFor(null);
      qc.invalidateQueries({ queryKey: ['approvals', wsId] });
      qc.invalidateQueries({ queryKey: ['registered-models', 'versions', modelId] });
      qc.invalidateQueries({ queryKey: ['registered-models', 'detail', modelId] });
    },
  });

  const allVersions = versions.data ?? [];
  // Versions made from files logged from code are kept for lineage and download, never served.
  const deployable = allVersions.filter((v) => v.deployable !== false);
  const deployTarget =
    deployable.find((v) => v.id === model.data?.current_version_id) ??
    deployable.find((v) => v.status !== 'archived') ??
    deployable[0] ??
    null;
  const promoteTarget = allVersions.find((v) => v.status === 'staging') ?? null;
  const busy = setStatus.isPending || rollback.isPending || requestPromotion.isPending;
  // One line for whichever write failed last, so a rejected promote/archive/
  // rollback never looks like a dead button.
  const actionError =
    setStatus.error ?? rollback.error ?? requestPromotion.error ?? executeApproval.error;

  // Archiving the current version is refused with a way out: make another one current, or (admins) none.
  const blocked = setStatus.error ? parseApiError(setStatus.error) : null;
  const leaveBlock =
    blocked?.code === 'current_version_cannot_leave'
      ? {
          versionId: setStatus.variables?.versionId ?? '',
          suggestedId: typeof blocked.params.suggested_version_id === 'string' ? blocked.params.suggested_version_id : null,
          suggested: blocked.params.suggested_version,
        }
      : null;

  const pendingRequest = requestPromotion.error ? parseApiError(requestPromotion.error).code === 'promotion_already_requested' : false;

  const [deleteOpen, setDeleteOpen] = useState(false);
  const hasProduction = allVersions.some((v) => v.status === 'production');
  const deleteBlocked = hasProduction
    ? t('modelDetail.deleteBlockedProduction')
    : modelDeployments.length > 0
      ? t('modelDetail.deleteBlockedDeployed', { count: modelDeployments.length })
      : null;
  const deleteModel = useMutation({
    mutationFn: () => registryApi.delete(modelId),
    onSuccess: () => {
      qc.removeQueries({ queryKey: ['registered-models', 'detail', modelId] });
      qc.invalidateQueries({ queryKey: ['registered-models'] });
      nav(`/workspaces/${wsId}/models`);
    },
  });

  if (model.isError) {
    return (
      <div className="space-y-3 py-6" role="alert">
        <h1 className="text-lg font-semibold">{t('modelDetail.loadErrorTitle')}</h1>
        <ErrorBanner error={model.error} />
        <Button onClick={() => void model.refetch()}>{t('actions.retry', { ns: 'common' })}</Button>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title={model.data?.name ?? '…'}
        meta={
          <>
            {model.data?.description ? <span>{model.data.description}</span> : null}
            <span>
              {model.data?.current_version_id ? (
                <Trans
                  t={t}
                  i18nKey="modelDetail.currentVersion"
                  values={{ id: model.data.current_version_id.slice(0, 8) }}
                  components={{ code: <code /> }}
                />
              ) : (
                t('modelDetail.currentVersionNone')
              )}
            </span>
          </>
        }
        primary={
          canWrite && deployTarget
            ? {
                label: t('modelDetail.deploy'),
                icon: Rocket,
                title: t('modelDetail.deployTitle'),
                onClick: () => setDeployingVersion(deployTarget),
                disabled: busy,
              }
            : undefined
        }
        secondary={
          canWrite && promoteTarget
            ? [
                {
                  label: t('modelDetail.requestPromote'),
                  icon: ShieldCheck,
                  title: t('modelDetail.requestPromoteTitle'),
                  onClick: () => requestPromotion.mutate(promoteTarget.id),
                  disabled: busy,
                },
              ]
            : undefined
        }
        overflow={[
          { label: t('modelDetail.openInbox'), to: `/workspaces/${wsId}/models?tab=approvals` },
          { label: t('modelDetail.viewLineage'), to: `/workspaces/${wsId}/models?tab=lineage` },
          ...(canWrite
            ? [
                {
                  label: t('modelDetail.deleteModel'),
                  destructive: true,
                  onSelect: () => setDeleteOpen(true),
                } satisfies MenuEntry,
              ]
            : []),
        ]}
      />

      {/* Phase 12 approval banner — shows after the user has opened
          a "request promotion" workflow on a version. It starts pending:
          a workspace admin other than the requester must approve it in
          the inbox, then it can be executed. */}
      {requestedFor && (
        <div
          className={`card text-sm ${
            requestedFor.status === 'approved'
              ? 'border-success-400'
              : 'border-accent-400'
          }`}
        >
          <p className="font-medium">
            {requestedFor.status === 'approved'
              ? t('modelDetail.promotionApproved')
              : t('modelDetail.promotionPending')}
          </p>
          <p className="muted small mt-1">
            {t(
              requestedFor.status === 'approved'
                ? 'modelDetail.signaturesReady'
                : 'modelDetail.signaturesWaiting',
              { signatures: requestedFor.signatures, required: requestedFor.required },
            )}
          </p>
          <div className="flex gap-2 mt-3">
            {requestedFor.status === 'approved' && (
              <button
                type="button"
                className="btn-primary text-xs"
                onClick={() => executeApproval.mutate(requestedFor.approvalId)}
                disabled={executeApproval.isPending}
              >
                {executeApproval.isPending ? t('modelDetail.executing') : t('modelDetail.execute')}
              </button>
            )}
            <button
              type="button"
              className="btn-secondary text-xs"
              onClick={() => nav(`/workspaces/${wsId}/models?tab=approvals`)}
            >
              {t('modelDetail.openInbox')}
            </button>
            <button
              type="button"
              className="btn-secondary text-xs"
              onClick={() => setRequestedFor(null)}
            >
              {t('modelDetail.dismiss')}
            </button>
          </div>
        </div>
      )}

      {actionError && (
        <div role="alert" className="space-y-2 text-sm text-danger-700 dark:text-danger-400">
          <p>{t('modelDetail.actionFailed', { message: errorMessage(actionError) })}</p>
          {pendingRequest && (
            <button
              type="button"
              className="btn-secondary text-xs"
              onClick={() => nav(`/workspaces/${wsId}/models?tab=approvals`)}
            >
              {t('modelDetail.openPending')}
            </button>
          )}
          {leaveBlock && (
            <div className="flex flex-wrap gap-2">
              {leaveBlock.suggestedId && (
                <button
                  type="button"
                  className="btn-secondary text-xs"
                  disabled={busy}
                  onClick={() => rollback.mutate(leaveBlock.suggestedId!)}
                >
                  {t('modelDetail.makeCurrentFirst', { version: String(leaveBlock.suggested ?? '') })}
                </button>
              )}
              {isAdmin && (
                <button
                  type="button"
                  className="btn-secondary text-xs"
                  disabled={busy}
                  onClick={() => setStatus.mutate({ versionId: leaveBlock.versionId, status: 'archived', noCurrent: true })}
                >
                  {t('modelDetail.noCurrent')}
                </button>
              )}
            </div>
          )}
        </div>
      )}

      <section>
        <h2 className="h-section mb-3">
          <WithHelp id="runs.versions">{t('modelDetail.versionsTitle', { n: versions.data?.length ?? 0 })}</WithHelp>
        </h2>
        {versions.isLoading && (
          <div className="card text-sm text-ink-500">{t('states.loading', { ns: 'common' })}</div>
        )}
        {versions.isError && (
          <div className="card space-y-3" role="alert">
            <p className="text-sm text-danger-700 dark:text-danger-400">
              {errorMessage(versions.error)}
            </p>
            <Button onClick={() => void versions.refetch()}>
              {t('actions.retry', { ns: 'common' })}
            </Button>
          </div>
        )}
        {versions.data && versions.data.length === 0 && (
          <div className="rounded-xl border border-dashed border-ink-300 dark:border-ink-700 p-8 text-center">
            <p className="text-sm text-ink-500">
              {t('modelDetail.versionsEmpty')}
            </p>
          </div>
        )}
        {versions.data && versions.data.length > 0 && (
          <ul className="space-y-2">
            {versions.data.map((v) => (
              <VersionRow
                key={v.id}
                version={v}
                modelName={model.data?.name ?? 'model'}
                isCurrent={v.id === model.data?.current_version_id}
                deployments={deploymentsByVersion.get(v.id) ?? []}
                onPromote={() => requestPromotion.mutate(v.id)}
                onArchive={() =>
                  setStatus.mutate({
                    versionId: v.id,
                    // Archive bypasses the approval gate — it's not
                    // adding production exposure.
                    status: 'archived',
                  })
                }
                onRollback={() => rollback.mutate(v.id)}
                onDeploy={() => setDeployingVersion(v)}
                onPushToHub={() => setPushingVersion(v)}
                canWrite={canWrite}
                canRollback={isAdmin}
                disabled={
                  setStatus.isPending ||
                  rollback.isPending ||
                  requestPromotion.isPending
                }
              />
            ))}
          </ul>
        )}
      </section>

      {pushingVersion && (
        <PushToHubDialog
          workspaceId={wsId}
          version={pushingVersion}
          modelName={model.data?.name ?? 'model'}
          open
          onClose={() => setPushingVersion(null)}
        />
      )}
      <AliasesCard modelId={modelId} versions={versions.data ?? []} canWrite={canWrite} />
      <TransfersCard
        wsId={wsId}
        modelId={modelId}
        modelName={model.data?.name ?? 'model'}
        versions={versions.data ?? []}
        canWrite={canWrite}
      />
      <CiLinksCard wsId={wsId} modelId={modelId} canAdmin={isAdmin} />
      <section aria-labelledby="g2-comments" className="space-y-3">
        <h2 id="g2-comments" className="h-section">{t('govern2.comments.modelTitle')}</h2>
        <CommentsPanel target="registered_model" targetId={modelId} projectId={null} workspaceId={wsId} />
      </section>

      {deployingVersion && (
        <DeployDialog
          modelId={modelId}
          version={deployingVersion}
          isAdmin={isAdmin}
          onClose={() => setDeployingVersion(null)}
          onDeployed={(d) => {
            setDeployingVersion(null);
            qc.invalidateQueries({ queryKey: ['deployments'] });
            nav(`/deployments/${d.id}`);
          }}
        />
      )}

      {deleteOpen && (
        <DeleteModelDialog
          name={model.data?.name ?? ''}
          blocked={deleteBlocked}
          pending={deleteModel.isPending}
          error={deleteModel.error}
          onClose={() => {
            setDeleteOpen(false);
            deleteModel.reset();
          }}
          onConfirm={() => deleteModel.mutate()}
        />
      )}
      <LineageToggle wsId={wsId} kind="registered_model" id={modelId} />
    </div>
  );
}

function VersionRow({
  version,
  modelName,
  isCurrent,
  deployments,
  onPromote,
  onArchive,
  onRollback,
  onDeploy,
  onPushToHub,
  canWrite,
  canRollback,
  disabled,
}: {
  version: RegisteredModelVersion;
  modelName: string;
  isCurrent: boolean;
  deployments: Deployment[];
  onPromote: () => void;
  onArchive: () => void;
  onRollback: () => void;
  onDeploy: () => void;
  onPushToHub: () => void;
  canWrite: boolean;
  canRollback: boolean;
  disabled: boolean;
}) {
  const { t } = useTranslation('models');
  const { t: tDeploy } = useTranslation('deploy');
  const metrics = version.metrics ?? {};
  const promotedLine = version.promoted_at
    ? t('modelDetail.promotedAt', { date: formatDateTime(version.promoted_at) })
    : t('modelDetail.notPromoted');
  const rowMenu: MenuEntry[] = [];
  if (version.status !== 'production') {
    rowMenu.push({
      label: t('modelDetail.requestPromote'),
      onSelect: onPromote,
      disabled,
    });
  }
  if (version.status === 'archived' && canRollback) {
    rowMenu.push({
      label: t('modelDetail.rollback'),
      onSelect: onRollback,
      disabled,
      confirm: {
        title: t('modelDetail.rollbackTitle'),
        body: t('modelDetail.rollbackBody'),
        confirmLabel: t('modelDetail.rollback'),
      },
    });
  }
  if (version.status === 'production') {
    rowMenu.push({ type: 'separator' });
    rowMenu.push({
      label: t('modelDetail.archive'),
      destructive: true,
      disabled,
      onSelect: onArchive,
      confirm: {
        title: t('modelDetail.archiveTitle'),
        body: t('modelDetail.archiveBody'),
        confirmLabel: t('modelDetail.archive'),
      },
    });
  }
  rowMenu.push({ type: 'separator' });
  rowMenu.push({
    label: t('hubPush.menu'),
    onSelect: onPushToHub,
    // Versions imported under a restrictive license are never offered for upload.
    disabled: pushBlockedByLicense(version.params),
  });
  const primary =
    metrics.Accuracy ?? metrics.AUC ?? metrics.F1 ?? metrics.R2 ?? null;

  return (
    <li
      className={`card flex items-start gap-4 ${
        isCurrent ? 'ring-1 ring-success-400 dark:ring-success-500' : ''
      }`}
    >
      <div className="shrink-0">
        <p className="text-xs text-ink-500">{t('modelDetail.versionPrefix')}</p>
        <p className="text-2xl font-bold tabular-nums">{version.version}</p>
      </div>
      <div className="flex-1 min-w-0">
        <div className="flex items-center gap-2 flex-wrap">
          <StatusChip tone={STATUS_TONE[version.status] ?? 'neutral'}>
            {STATUS_KEY[version.status] ? t(STATUS_KEY[version.status]) : version.status}
          </StatusChip>
          {isCurrent && (
            <StatusChip tone="success">{t('modelDetail.current')}</StatusChip>
          )}
          <code className="text-xs text-ink-500">
            {version.id.slice(0, 8)}…
          </code>
        </div>
        <p className="text-xs text-ink-500 mt-1">
          {promotedLine}
        </p>
        {primary !== null && (
          <p className="text-xs text-ink-700 dark:text-ink-300 mt-1 tabular-nums">
            <Trans
              t={t}
              i18nKey="modelDetail.primaryMetric"
              values={{ value: formatDecimal(Number(primary), 4) }}
              components={{ strong: <strong /> }}
            />
          </p>
        )}
        {version.notes && (
          <p className="text-xs text-ink-600 dark:text-ink-300 mt-1">
            {version.notes}
          </p>
        )}
        {deployments.length > 0 && (
          <div className="mt-2 flex items-center gap-1.5 flex-wrap">
            <span className="text-[10px] uppercase tracking-wider text-ink-500 mr-1">
              {t('modelDetail.live')}
            </span>
            {deployments.map((d) => (
              <Link
                key={d.id}
                to={`/deployments/${d.id}`}
                className="text-[11px] px-2 py-0.5 rounded bg-success-500/15 text-success-700 dark:text-success-300 hover:opacity-80 font-mono"
                title={t('modelDetail.liveLinkTitle', {
                  status: statusLabel(tDeploy, d.status),
                  slug: d.endpoint_slug,
                })}
              >
                /{d.endpoint_slug}
              </Link>
            ))}
          </div>
        )}
      </div>
      <div className="flex shrink-0 flex-wrap items-center justify-end gap-1.5">
        {/* Every version can be downloaded, not only the current one. */}
        <ModelDownloadButton
          compact
          model={{
            runId: version.run_id ?? '',
            trialId: version.trial_id ?? version.id,
            modelId: `${modelName}_v${version.version}`,
            name: `${modelName} v${version.version}`,
            hasArtifact: !!version.run_id && !!version.trial_id && !!version.stored_path,
            sizeBytes: version.size_bytes,
          }}
        />
        {canWrite && (
          <>
            {version.deployable !== false && (
              <button
                type="button"
                className="btn-secondary text-xs"
                onClick={onDeploy}
                disabled={disabled}
                title={t('modelDetail.deployTitle')}
              >
                {t('modelDetail.deploy')}
              </button>
            )}
            {rowMenu.length > 0 && <OverflowMenu items={rowMenu} />}
          </>
        )}
      </div>
    </li>
  );
}

// ─── Deploy dialog (per-version) ─────────────────────────────────────

function DeployDialog({
  modelId,
  version,
  onClose,
  onDeployed,
  isAdmin = false,
}: {
  modelId: string;
  version: RegisteredModelVersion;
  onClose: () => void;
  onDeployed: (d: Deployment) => void;
  isAdmin?: boolean;
}) {
  const { t } = useTranslation('models');
  const { t: tDeploy } = useTranslation('deploy');
  const [slug, setSlug] = useState('');
  const [touched, setTouched] = useState(false);
  // A free slug that names the model (name, algorithm, recipe).
  const suggestion = useQuery({
    queryKey: ['registered-models', modelId, 'versions', version.id, 'deploy-suggestion'],
    queryFn: () => registryApi.deploySuggestion(modelId, version.id),
    retry: false,
  });
  const suggested = suggestion.data?.endpoint_slug;
  useEffect(() => {
    if (!touched && suggested) setSlug(suggested);
  }, [touched, suggested]);
  const [authMode, setAuthMode] = useState<'workspace' | 'api-key' | 'public'>(
    'workspace',
  );

  const deploy = useMutation({
    mutationFn: () =>
      registryApi.deploy(modelId, version.id, {
        endpoint_slug: slug,
        auth_mode: authMode,
      }),
    onSuccess: (d) => onDeployed(d),
  });

  const slugValid = SLUG_RE.test(slug);

  return (
    <Dialog
      open
      onClose={onClose}
      size="md"
      title={t('deployDialog.title', { version: version.version })}
      description={t('deployDialog.description')}
    >
      <div className="space-y-4">
        <div>
          <HelpLabel htmlFor="dep-slug" help="deploy.rmDeploySlug">
            {t('deployDialog.slugLabel')} <span className="text-danger-700 dark:text-danger-400" aria-hidden>*</span>
          </HelpLabel>
          <input
            id="dep-slug"
            className="input"
            value={slug}
            onChange={(e) => {
              setTouched(true);
              setSlug(e.target.value.toLowerCase());
            }}
            placeholder={t('deployDialog.slugPlaceholder')}
            required
            autoFocus
          />
          {suggestion.data?.model && (
            <p className="hint mt-1" data-testid="deploy-model">
              {tDeploy('model.suggested', { summary: modelSummary(tDeploy, suggestion.data.model) })}
            </p>
          )}
          <p className="hint mt-1">
            {t('deployDialog.slugHint')}
          </p>
          {slug && !slugValid && (
            <p className="error mt-1">
              <Trans
                t={t}
                i18nKey="deployDialog.slugInvalid"
                values={{ pattern: SLUG_PATTERN }}
                components={{ code: <code className="font-mono" /> }}
              />
            </p>
          )}
        </div>

        <div>
          <HelpLabel htmlFor="dep-auth" help="deploy.accessMode">
            {t('deployDialog.authLabel')}
          </HelpLabel>
          <select
            id="dep-auth"
            className="input"
            value={authMode}
            onChange={(e) =>
              setAuthMode(e.target.value as 'workspace' | 'api-key' | 'public')
            }
          >
            <option value="workspace">{t('deployDialog.authWorkspace')}</option>
            <option value="api-key">{t('deployDialog.authApiKey')}</option>
            {isAdmin && <option value="public">{t('deployDialog.authPublic')}</option>}
          </select>
            {authMode === 'public' && (
              <p role="status" className="mt-1 text-xs text-amber-700 dark:text-amber-400">{t('deployDialog.authPublicWarning')}</p>
            )}
        </div>

        {deploy.error && <ErrorBanner error={deploy.error} />}

        <div className="flex items-center justify-end gap-2 pt-2">
          <button type="button" onClick={onClose} className="btn-secondary">
            {t('actions.cancel', { ns: 'common' })}
          </button>
          <button
            type="button"
            onClick={() => deploy.mutate()}
            disabled={!slugValid || deploy.isPending}
            className="btn-primary"
          >
            {deploy.isPending ? t('deployDialog.submitting') : t('deployDialog.submit')}
          </button>
        </div>
      </div>
    </Dialog>
  );
}


// --- Delete dialog (typed-name confirm) ------------------------------

function DeleteModelDialog({
  name,
  blocked,
  pending,
  error,
  onClose,
  onConfirm,
}: {
  name: string;
  blocked: string | null;
  pending: boolean;
  error: unknown;
  onClose: () => void;
  onConfirm: () => void;
}) {
  const { t } = useTranslation('models');
  const [typed, setTyped] = useState('');
  const matches = typed.trim() === name && name !== '';
  return (
    <Dialog open onClose={onClose} size="sm" title={t('modelDetail.deleteTitle')}>
      <div className="space-y-4">
        <p className="text-sm text-ink-700 dark:text-ink-300">
          {t('modelDetail.deleteBody', { name })}
        </p>
        {blocked ? (
          <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
            {blocked}
          </p>
        ) : (
          <div>
            <HelpLabel htmlFor="del-model-name" help="workspace.rmConfirmName">
              {t('modelDetail.deleteTypeName')}
            </HelpLabel>
            <input
              id="del-model-name"
              className="input w-full"
              value={typed}
              onChange={(e) => setTyped(e.target.value)}
              placeholder={name}
              autoComplete="off"
              autoFocus
            />
          </div>
        )}
        {error ? (
          <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
            {errorMessage(error)}
          </p>
        ) : null}
        <div className="flex items-center justify-end gap-2">
          <button type="button" className="btn-secondary" onClick={onClose}>
            {t('actions.cancel', { ns: 'common' })}
          </button>
          <button
            type="button"
            className="btn-danger"
            disabled={!!blocked || !matches || pending}
            onClick={onConfirm}
          >
            {pending ? t('modelDetail.deleting') : t('modelDetail.deleteModel')}
          </button>
        </div>
      </div>
    </Dialog>
  );
}
