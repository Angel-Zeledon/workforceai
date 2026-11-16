/**
 * Pipeline-versions panel + rollback control for a deployment.
 *
 * Lists every Pipeline in the same family as the deployment's current
 * pipeline. Lets the user repoint the deployment at a different version.
 * The in-memory registry is evicted server-side; the next /predict
 * reloads the new artifact.
 */

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { deploymentsApi, pipelinesApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import type { Pipeline } from '@/api/types';
import { formatDateTime } from '@/i18n/format';
import { StatusChip } from '@/components/deploy/StatusChip';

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
  const versions = useQuery({
    queryKey: ['pipelines', currentPipelineId, 'versions'],
    queryFn: () => pipelinesApi.versions(currentPipelineId!),
    enabled: !!currentPipelineId,
  });

  const rollback = useMutation({
    mutationFn: (pipeline_id: string) =>
      deploymentsApi.rollback(deploymentId, { pipeline_id }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['deployments', deploymentId] });
      qc.invalidateQueries({
        queryKey: ['pipelines', currentPipelineId, 'versions'],
      });
    },
  });

  if (versions.isPending) {
    return (
      <section>
        <h2 className="h-section mb-3">{t('versions.title')}</h2>
        <div className="card text-sm text-ink-500">{t('versions.loading')}</div>
      </section>
    );
  }
  const items: Pipeline[] = versions.data?.items ?? [];
  if (items.length <= 1) {
    return (
      <section>
        <h2 className="h-section mb-3">{t('versions.title')}</h2>
        <p className="text-sm text-ink-500">{t('versions.single')}</p>
      </section>
    );
  }

  return (
    <section>
      <h2 className="h-section mb-3">{t('versions.title')}</h2>
      <div className="card overflow-hidden p-0">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-white text-ink-500 dark:bg-ink-900">
              <tr>
                <th className="px-4 py-2 text-left font-medium w-12">{t('versions.colVersion')}</th>
                <th className="px-4 py-2 text-left font-medium">{t('versions.colModel')}</th>
                <th className="px-4 py-2 text-left font-medium">{t('fields.created', { ns: 'common' })}</th>
                <th className="px-4 py-2 text-left font-medium">{t('versions.colSha')}</th>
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
                      {p.model_id ?? '—'}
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
                            if (confirm(t('versions.rollbackConfirm', { version: p.version }))) {
                              rollback.mutate(p.id);
                            }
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
      {rollback.error && (
        <p className="text-sm text-danger-700 dark:text-danger-400 mt-2">{errorMessage(rollback.error)}</p>
      )}
    </section>
  );
}
