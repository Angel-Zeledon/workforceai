import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useInfiniteQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { inboxApi, type ActivityPage, type InboxCategory, INBOX_CATEGORIES } from '@/api/inbox';
import { StatusChip } from '@/components/deploy/StatusChip';
import { Button } from '@/components/ui/Button';
import { Select } from '@/components/ui/Select';
import { HelpTip } from '@/components/ui/HelpTip';
import { formatDateTime, formatRelativeTime } from '@/i18n/format';
import { dyn, eventDetail, eventTitle, safeLink, severityTone } from './inbox.helpers';

export interface ActivityTimelineProps {
  workspaceId: string;
  /** A project's timeline. */
  projectId?: string;
  /** The timeline around one item (a run, a model, an endpoint ...). */
  entityKind?: string;
  entityId?: string;
  pageSize?: number;
  /** Hide the kind filter (embedded in a detail page). */
  hideFilter?: boolean;
  /** Hide the heading (the host page has its own). */
  hideTitle?: boolean;
}

/** What changed, newest first: for a workspace, a project or one item. Only what the caller can read. */
export function ActivityTimeline({
  workspaceId,
  projectId,
  entityKind,
  entityId,
  pageSize = 25,
  hideFilter = false,
  hideTitle = false,
}: ActivityTimelineProps) {
  const { t: tt } = useTranslation('inbox');
  const t = dyn(tt);
  const [category, setCategory] = useState<InboxCategory | ''>('');

  const feed = useInfiniteQuery<ActivityPage, Error, { pages: ActivityPage[] }, unknown[], string | undefined>({
    queryKey: ['activity', workspaceId, projectId ?? null, entityKind ?? null, entityId ?? null, category, pageSize],
    initialPageParam: undefined,
    queryFn: ({ pageParam }) => {
      const params = { before: pageParam, limit: pageSize };
      if (entityKind && entityId) return inboxApi.entityActivity(entityKind, entityId, { workspace_id: workspaceId, ...params });
      const cat = category || undefined;
      if (projectId) return inboxApi.projectActivity(projectId, { category: cat, ...params });
      return inboxApi.workspaceActivity(workspaceId, { category: cat, ...params });
    },
    getNextPageParam: (last) => last.next_before ?? undefined,
    enabled: !!workspaceId,
    retry: false,
  });
  const events = feed.data?.pages.flatMap((p) => p.items) ?? [];

  return (
    <section aria-label={t('activity.title')} className="space-y-3">
      {(!hideTitle || !hideFilter) && (
        <div className="flex flex-wrap items-center justify-between gap-2">
          {!hideTitle && (
            <h2 className="inline-flex items-center gap-1 text-[14px] font-semibold text-ink-900 dark:text-ink-50">
              {t('activity.title')}
              <HelpTip id="inbox.activity" />
            </h2>
          )}
          {!hideFilter && !entityKind && (
            <div className="flex items-center gap-2">
              <label htmlFor="activity-kind" className="text-[12px] text-ink-600 dark:text-ink-300">
                {t('activity.kind')}
              </label>
              <Select
                id="activity-kind"
                value={category}
                onChange={(v) => setCategory(v as InboxCategory | '')}
                options={[
                  { value: '', label: t('all') },
                  ...INBOX_CATEGORIES.map((c) => ({ value: c, label: t(`categories.${c}`) })),
                ]}
              />
            </div>
          )}
        </div>
      )}
      {feed.isLoading ? null : feed.isError ? (
        <p role="alert" className="text-[13px] text-danger-700 dark:text-danger-500">
          {t('activity.error')}
        </p>
      ) : events.length === 0 ? (
        <p className="text-[13px] text-ink-500">{t('activity.empty')}</p>
      ) : (
        <ol className="space-y-2" data-testid="activity-timeline">
          {events.map((e) => {
            const href = safeLink(e.link);
            const title = eventTitle(t, e);
            const detail = eventDetail(t, e);
            const who = e.actor?.name ?? e.actor_label;
            return (
              <li key={e.id} className="flex gap-3 rounded-lg border border-ink-100 px-3 py-2 dark:border-ink-800">
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    {href ? (
                      <Link to={href} className="text-[13px] font-medium text-ink-900 hover:underline dark:text-ink-50">
                        {title}
                      </Link>
                    ) : (
                      <span className="text-[13px] font-medium text-ink-900 dark:text-ink-50">{title}</span>
                    )}
                    {e.severity !== 'info' && (
                      <StatusChip tone={severityTone(e.severity)}>{t(`severity.${e.severity}`)}</StatusChip>
                    )}
                  </div>
                  {detail && <p className="mt-0.5 truncate text-[12px] text-ink-600 dark:text-ink-300">{detail}</p>}
                </div>
                <time
                  dateTime={e.created_at ?? undefined}
                  title={formatDateTime(e.created_at)}
                  className="shrink-0 text-right text-[11px] text-ink-500 dark:text-ink-400"
                >
                  {who ? <span className="block">{t('item.by', { name: who })}</span> : null}
                  {formatRelativeTime(e.created_at)}
                </time>
              </li>
            );
          })}
        </ol>
      )}
      {feed.hasNextPage && (
        <Button onClick={() => void feed.fetchNextPage()} disabled={feed.isFetchingNextPage}>
          {t('activity.more')}
        </Button>
      )}
    </section>
  );
}
