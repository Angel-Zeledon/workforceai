/** Saved versions of a dashboard; restoring copies an old one as a new current version. */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { dashboardsApi } from '@/api/endpoints';
import { Dialog } from '@/components/Dialog';
import { HelpTip } from '@/components/ui/HelpTip';
import { Button } from '@/components/ui/Button';
import { formatDateTime } from '@/i18n/format';

export function VersionsDialog({
  open,
  dashboardId,
  canWrite,
  onRestored,
  onClose,
}: {
  open: boolean;
  dashboardId: string;
  canWrite: boolean;
  onRestored: (version: number) => void;
  onClose: () => void;
}) {
  const { t } = useTranslation('dashboards');
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ['dashboard-versions', dashboardId],
    queryFn: () => dashboardsApi.versions(dashboardId),
    enabled: open,
  });
  const restore = useMutation({
    mutationFn: (version: number) => dashboardsApi.restore(dashboardId, version),
    onSuccess: (d) => {
      void qc.invalidateQueries({ queryKey: ['dashboard-versions', dashboardId] });
      onRestored(d.current_version);
    },
  });
  return (
    <Dialog open={open} onClose={onClose} title={<span className="inline-flex items-center gap-1.5">{t('versions')} <HelpTip id="data.dashboardVersions" /></span>} size="md">
      {restore.isError ? (
        <p role="alert" className="mb-2 text-sm text-danger-700 dark:text-danger-400">
          {errorMessage(restore.error)}
        </p>
      ) : null}
      <ul className="divide-y divide-ink-100 dark:divide-ink-800">
        {(q.data?.items ?? []).map((v) => (
          <li key={v.version} className="flex items-center justify-between gap-3 py-2 text-sm">
            <span>
              <span className="font-medium">{t('versionLine', { version: v.version })}</span>
              {v.version === q.data?.current_version ? <span className="ml-2 pill pill-neutral">{t('versionCurrent')}</span> : null}
              <span className="block text-xs text-ink-500">
                {[v.created_by, v.created_at ? formatDateTime(v.created_at) : null, v.note].filter(Boolean).join(' · ')}
              </span>
            </span>
            {canWrite && v.version !== q.data?.current_version ? (
              <Button variant="secondary" onClick={() => restore.mutate(v.version)} disabled={restore.isPending}>
                {t('restore')}
              </Button>
            ) : null}
          </li>
        ))}
      </ul>
    </Dialog>
  );
}
