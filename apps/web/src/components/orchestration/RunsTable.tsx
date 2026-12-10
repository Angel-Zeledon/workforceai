import { useQuery } from '@tanstack/react-query';
import { orchestrationApi } from '@/api/endpoints';
import { errorMessage } from '@/api/errors';
import { ACTIVE_RUN_STATUSES } from '@/api/orchestrationTypes';
import { formatDateTime } from '@/i18n/format';
import { RunStatusChip } from './RunView';
import { usePt } from './usePt';

export function RunsTable({
  workspaceId,
  pipelineId,
  onOpen,
}: {
  workspaceId: string;
  pipelineId?: string;
  onOpen: (runId: string, pipelineId: string) => void;
}) {
  const { t } = usePt();
  const runs = useQuery({
    queryKey: ['orch-runs', workspaceId, pipelineId ?? null],
    queryFn: () => orchestrationApi.runs(workspaceId, { pipeline_id: pipelineId, limit: 50 }),
    refetchInterval: (q) => (q.state.data?.items.some((r) => ACTIVE_RUN_STATUSES.includes(r.status)) ? 4000 : false),
  });
  if (runs.isLoading) return <p className="muted">{t('pipelines.loading')}</p>;
  if (runs.error) return <p role="alert" className="text-danger-600">{errorMessage(runs.error)}</p>;
  const items = runs.data?.items ?? [];
  if (!items.length) return <p className="muted">{t('pipelines.runs.empty')}</p>;
  return (
    <div className="overflow-x-auto">
      <table className="table w-full text-sm">
        <thead>
          <tr>
            <th>{t('pipelines.runs.columns.status')}</th>
            {!pipelineId && <th>{t('pipelines.runs.columns.pipeline')}</th>}
            <th>{t('pipelines.runs.columns.version')}</th>
            <th>{t('pipelines.runs.columns.trigger')}</th>
            <th>{t('pipelines.runs.columns.started')}</th>
          </tr>
        </thead>
        <tbody>
          {items.map((r) => (
            <tr key={r.id}>
              <td>
                <RunStatusChip status={r.status} />
              </td>
              {!pipelineId && <td>{r.pipeline_name ?? r.pipeline_id.slice(0, 8)}</td>}
              <td>v{r.version}</td>
              <td>{t(`pipelines.triggerKinds.${r.trigger_kind}`, { defaultValue: r.trigger_kind })}</td>
              <td>{r.started_at ?? r.created_at ? formatDateTime((r.started_at ?? r.created_at) as string) : '—'}</td>
              <td>
                <button type="button" className="link" onClick={() => onOpen(r.id, r.pipeline_id)}>
                  {t('pipelines.runs.open')}
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
