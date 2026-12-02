/** Scheduled predictions of a whole workspace (on the Schedules page): one line each, linking to the deployment. */

import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';
import { CalendarClock } from 'lucide-react';
import { predSchedulesApi } from '@/api/endpoints';
import { StatusChip } from '@/components/deploy/StatusChip';
import { Card } from '@/components/ui/Card';
import { formatDateTime, intlLocale } from '@/i18n/format';
import { describeTimetable } from './describe';

export function PredSchedulesList({ workspaceId }: { workspaceId: string }) {
  const { t } = useTranslation('deploy');
  const list = useQuery({
    queryKey: ['pred-schedules', 'workspace', workspaceId],
    queryFn: () => predSchedulesApi.listForWorkspace(workspaceId),
    enabled: !!workspaceId,
    retry: false,
  });
  // Nothing to say until something was scheduled (and no error banner on this page for it).
  if (!list.data || list.data.length === 0) return null;
  return (
    <Card
      header={
        <>
          <CalendarClock className="h-4 w-4" />
          <span>{t('predSchedule.workspaceList.title')}</span>
        </>
      }
    >
      <ul className="divide-y divide-ink-100 text-[13px] dark:divide-ink-800">
        {list.data.map((s) => (
          <li key={s.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2">
            <span className="font-medium">{s.name}</span>
            {!s.enabled && <StatusChip tone="neutral">{t('predSchedule.pausedChip')}</StatusChip>}
            {s.last_run && (
              <StatusChip tone={s.last_run.status === 'failed' ? 'danger' : s.last_run.status === 'succeeded' ? 'success' : 'neutral'}>
                {t(`predSchedule.status.${s.last_run.status}`)}
              </StatusChip>
            )}
            <span className="text-ink-500">{describeTimetable(t, intlLocale(), s.timetable, s.timezone)}</span>
            {s.enabled && s.next_run_at && (
              <span className="text-ink-500">{t('predSchedule.nextRun', { when: formatDateTime(s.next_run_at) })}</span>
            )}
            <Link
              className="ml-auto text-accent-700 hover:underline dark:text-accent-400"
              to={`/deployments/${s.deployment_id}?tab=schedule`}
            >
              {t('predSchedule.deploymentLink', { slug: s.deployment_slug ?? '' })}
            </Link>
          </li>
        ))}
      </ul>
    </Card>
  );
}
