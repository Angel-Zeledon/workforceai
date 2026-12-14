/**
 * Pipeline-versions panel + rollback control for a deployment.
 *
 * Lists every Pipeline in the same family as the deployment's current
 * pipeline. Lets the user repoint the deployment at a different version.
 * The in-memory registry is evicted server-side; the next /predict
 * reloads the new artifact.
 */

import { WithHelp } from '@/components/ui/HelpTip';
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { deploymentsApi, pipelinesApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import type { Pipeline } from '@/api/types';
import { formatDateTime } from '@/i18n/format';
import { StatusChip } from '@/components/deploy/StatusChip';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { useModelNames } from '@/hooks/useModelNames';

export interface DeploymentVersionsCardProps {
  deploymentId: string;
  currentPipelineId: string | null;
  /** False for read-only workspace roles: the rollback buttons are hidden. */
  canWrite?: boolean;
}

export function DeploymentVersionsCard({
  deploymentId,
  currentPipelineId,
  canWrite = true,
}: DeploymentVersionsCardProps) {
  const { t } = useTranslation('deploy');
  const qc = useQueryClient();
  const [pendingRollback, setPendingRollback] = useState<Pipeline | null>(null);
  const models = useModelNames();
  const versions = useQuery({
    queryKey: ['pipelines', currentPipelineId, 'versions'],
    queryFn: () => pipelinesApi.versions(currentPipelineId!),
    enabled: !!currentPipelineId,
  });

  const rollback = useMutation({
    mutationFn: (pipeline_id: string) =>
      deploymentsApi.rollback(deploymentId, { pipeline_id }),
    onSuccess: () => {
      setPendingRollback(null);
      qc.invalidateQueries({ queryKey: ['deployments', deploymentId] });
      qc.invalidateQueries({
        queryKey: ['pipelines', currentPipelineId, 'versions'],
      });
    },
  });

  // A deployment without a pipeline has no version family: the query is
  // disabled (and stays `pending` forever), so this must be checked first.
  if (!currentPipelineId) {
    return (
      <section>
        <h2 className="h-section mb-3"><WithHelp id="deploy.versions">{t('versions.title')}</WithHelp></h2>
        <p className="text-sm text-ink-500">{t('versions.single')}</p>
      </section>
    );
  }
  if (versions.isError) {
    return (
      <section>
        <h2 className="h-section mb-3"><WithHelp id="deploy.versions">{t('versions.title')}</WithHelp></h2>
        <RetryErrorCard
          title={t('versions.loadError')}
          error={versions.error}
          onRetry={() => void versions.refetch()}
        />
      </section>
    );
  }
  if (versions.isPending) {
    return (
      <section>
        <h2 className="h-section mb-3"><WithHelp id="deploy.versions">{t('versions.title')}</WithHelp></h2>
        <div className="card text-sm text-ink-500">{t('versions.loading')}</div>
      </section>
    );
  }
  const items: Pipeline[] = versions.data?.items ?? [];
  if (items.length <= 1) {
    return (
      <section>
        <h2 className="h-section mb-3"><WithHelp id="deploy.versions">{t('versions.title')}</WithHelp></h2>
        <p className="text-sm text-ink-500">{t('versions.single')}</p>
      </section>
    );
  }

  return (
    <section>
      <h2 className="h-section mb-3"><WithHelp id="deploy.versions">{t('versions.title')}</WithHelp></h2>
      <div className="card overflow-hidden p-0">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-white text-ink-500 dark:bg-ink-900">
              <tr>
                <th className="px-4 py-2 text-left font-medium w-12">{t('versions.colVersion')}</th>
                <th className="px-4 py-2 text-left font-medium">{t('versions.colModel')}</th>
                <th className="px-4 py-2 text-left font-medium">{t('fields.created', { ns: 'common' })}</th>
                <th className="px-4 py-2 text-left font-medium"><WithHelp id="deploy.sha256">{t('versions.colSha')}</WithHelp></th>
                <th className="px-4 py-2 text-right font-medium">{t('versions.colAction')}</th>
              </tr>
            </thead>
            <tbody>
              {items.map((p) => {
                const isCurrent = p.id === currentPipelineId;
                return (
                  <tr
                    key={p.id}
                    className="border-t border-ink-200 dark:border-ink-800 hover:bg-ink-50 dark:hover:bg-ink-950/40"
                  >
                    <td className="px-4 py-2 font-mono text-ink-900 dark:text-ink-50">
                      {t('versions.version', { version: p.version })}
                    </td>
                    <td className="px-4 py-2 text-ink-700 dark:text-ink-300">
                      {models.resolve(p.model_id) ?? '—'}
                    </td>
                    <td className="px-4 py-2 text-xs text-ink-500 whitespace-nowrap">
                      {formatDateTime(p.created_at)}
                    </td>
                    <td
                      className="px-4 py-2 font-mono text-xs text-ink-500 max-w-[12rem] truncate"
                      title={p.sha256 ?? ''}
                    >
                      {p.sha256 ? `${p.sha256.slice(0, 12)}…` : '—'}
                    </td>
                    <td className="px-4 py-2 text-right">
                      {isCurrent ? (
                        <StatusChip tone="success">{t('versions.active')}</StatusChip>
                      ) : !canWrite ? null : (
                        <button
                          className="text-xs text-accent-600 hover:underline"
                          disabled={rollback.isPending}
                          onClick={() => {
                            rollback.reset();
                            setPendingRollback(p);
                          }}
                        >
                          {t('versions.rollback', { version: p.version })}
                        </button>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
      <Dialog
        open={pendingRollback !== null}
        onClose={() => setPendingRollback(null)}
        title={t('versions.rollbackTitle')}
        size="sm"
        footer={
          <>
            <Button onClick={() => setPendingRollback(null)}>
              {t('actions.cancel', { ns: 'common' })}
            </Button>
            <Button
              variant="primary"
              disabled={rollback.isPending}
              onClick={() => pendingRollback && rollback.mutate(pendingRollback.id)}
            >
              {rollback.isPending
                ? t('versions.rollingBack')
                : t('versions.rollback', { version: pendingRollback?.version })}
            </Button>
          </>
        }
      >
        <p className="text-[13px] text-ink-700 dark:text-ink-200">
          {t('versions.rollbackConfirm', { version: pendingRollback?.version })}
        </p>
        {rollback.error && (
          <p role="alert" className="mt-2 text-sm text-danger-700 dark:text-danger-400">
            {errorMessage(rollback.error)}
          </p>
        )}
      </Dialog>
    </section>
  );
}
