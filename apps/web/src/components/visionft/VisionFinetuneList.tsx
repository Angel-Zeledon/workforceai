/** Fine-tunings of the workspace: status, epoch, result metrics, cancel and the training job behind each. */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { errorMessage, localizeCode } from '@/api/errors';
import { modelBreadthApi, type VisionFinetune } from '@/api/modelBreadth';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';
import { EMPTY_VALUE, formatDateTime, formatDecimal } from '@/i18n/format';
import { ACTIVE, lastEpoch } from './visionft.helpers';

const PILL: Record<string, string> = {
  queued: 'pill-neutral',
  running: 'pill-accent',
  succeeded: 'pill-success',
  failed: 'pill-danger',
  cancelled: 'pill-warn',
};

function Row({ f, wsId, projectId }: { f: VisionFinetune; wsId: string; projectId?: string }) {
  const { t } = useTranslation('settings');
  const qc = useQueryClient();
  const detail = useQuery({
    queryKey: ['vision-finetune', f.id],
    queryFn: () => modelBreadthApi.finetune(f.id),
    enabled: ACTIVE.has(f.status),
    refetchInterval: 5000,
  });
  const cancel = useMutation({
    mutationFn: () => modelBreadthApi.cancelFinetune(f.id),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['vision-finetunes', wsId] }),
  });
  const cur = detail.data ?? f;
  const epoch = lastEpoch(cur);
  const status = cur.status;
  const known = ['queued', 'running', 'succeeded', 'failed', 'cancelled'].includes(status);
  return (
    <li className="space-y-1 py-2 text-sm" data-testid="finetune-row">
      <div className="flex flex-wrap items-center gap-2">
        <strong>{f.name}</strong>
        <span className="text-ink-600 dark:text-ink-300" data-i18n-ignore>{f.base_model_name}</span>
        <span className={PILL[status] ?? 'pill-neutral'}>{known ? t(`breadth.finetune.states.${status as 'queued'}`) : status}</span>
        {epoch ? (
          <span className="text-xs text-ink-500">
            {epoch.total ? t('breadth.finetune.epochOf', { epoch: epoch.epoch, total: epoch.total }) : t('breadth.finetune.epoch', { epoch: epoch.epoch })}
          </span>
        ) : null}
        <span className="text-xs text-ink-500">{formatDateTime(f.created_at)}</span>
        {ACTIVE.has(status) ? (
          <Button onClick={() => cancel.mutate()} disabled={cancel.isPending}>{t('breadth.finetune.cancel')}</Button>
        ) : null}
        {f.training_job_id && projectId ? (
          <Link
            className="text-xs text-accent-700 hover:underline dark:text-accent-300"
            to={`/workspaces/${wsId}/projects/${projectId}/training-jobs/${f.training_job_id}`}
          >
            {t('breadth.finetune.openJob')}
          </Link>
        ) : null}
      </div>
      {cur.metrics && Object.keys(cur.metrics).length > 0 ? (
        <p className="flex flex-wrap items-center gap-x-3 text-xs text-ink-600 dark:text-ink-300">
          {Object.entries(cur.metrics).map(([k, v]) => (
            <span key={k}>
              <span data-i18n-ignore>{k}</span>: {formatDecimal(v, 4)}
            </span>
          ))}
          <HelpTip id="runs.visionMetrics" />
        </p>
      ) : null}
      {cur.status === 'failed' ? (
        <p role="alert" className="text-xs text-danger-700 dark:text-danger-400">
          {localizeCode(cur.error_code, null, cur.error) ?? EMPTY_VALUE}
        </p>
      ) : null}
      {cancel.error ? <p role="alert" className="text-xs text-danger-700 dark:text-danger-400">{errorMessage(cancel.error)}</p> : null}
    </li>
  );
}

export function VisionFinetuneList({ wsId, projectId }: { wsId: string; projectId?: string }) {
  const { t } = useTranslation('settings');
  const runs = useQuery({
    queryKey: ['vision-finetunes', wsId],
    queryFn: () => modelBreadthApi.finetunes(wsId),
    refetchInterval: 10_000,
  });
  if (runs.isError) return <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">{errorMessage(runs.error)}</p>;
  return (runs.data ?? []).length ? (
    <ul className="divide-y divide-ink-200 dark:divide-ink-800" aria-label={t('breadth.finetune.listAria')}>
      {(runs.data ?? []).map((r) => (
        <Row key={r.id} f={r} wsId={wsId} projectId={projectId} />
      ))}
    </ul>
  ) : (
    <p className="text-sm text-ink-500">{t('breadth.finetune.none')}</p>
  );
}
