import { useState } from 'react';
import { useInfiniteQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { inboxApi, INBOX_CATEGORIES, type InboxCategory, type InboxItem, type InboxPage } from '@/api/inbox';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { dyn } from './inbox.helpers';
import { InboxList } from './InboxList';

/** The inbox tab: your items with read state, a kind filter, "unread only" and "mark all as read". */
export function InboxFeed({ workspaceId }: { workspaceId: string }) {
  const { t: tt } = useTranslation('inbox');
  const t = dyn(tt);
  const qc = useQueryClient();
  const [unreadOnly, setUnreadOnly] = useState(false);
  const [category, setCategory] = useState<InboxCategory | ''>('');

  const feed = useInfiniteQuery<InboxPage, Error, { pages: InboxPage[] }, unknown[], string | undefined>({
    queryKey: ['inbox', 'page', workspaceId, unreadOnly, category],
    initialPageParam: undefined,
    queryFn: ({ pageParam }) =>
      inboxApi.list({
        workspace_id: workspaceId,
        unread: unreadOnly || undefined,
        category: category || undefined,
        before: pageParam,
        limit: 30,
      }),
    getNextPageParam: (last) => last.next_before ?? undefined,
    enabled: !!workspaceId,
    retry: false,
  });
  const mark = useMutation({
    mutationFn: (b: Parameters<typeof inboxApi.markRead>[0]) => inboxApi.markRead(b),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['inbox'] }),
  });
  const items = feed.data?.pages.flatMap((p) => p.items) ?? [];
  const unread = feed.data?.pages[0]?.unread ?? 0;

  return (
    <section aria-label={t('tabs.inbox')} className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="inline-flex items-center gap-1 text-[14px] font-semibold text-ink-900 dark:text-ink-50">
          {t('tabs.inbox')}
          <HelpTip id="inbox.inbox" />
        </h2>
        <div className="flex flex-wrap items-center gap-3">
          <label className="inline-flex items-center gap-1.5 text-[12px] text-ink-700 dark:text-ink-200">
            <input type="checkbox" checked={unreadOnly} onChange={(e) => setUnreadOnly(e.target.checked)} />
            {t('list.unreadOnly')}
          </label>
          <label htmlFor="inbox-category" className="sr-only">
            {t('list.category')}
          </label>
          <Select
            id="inbox-category"
            value={category}
            onChange={(v) => setCategory(v as InboxCategory | '')}
            options={[{ value: '', label: t('all') }, ...INBOX_CATEGORIES.map((c) => ({ value: c, label: t(`categories.${c}`) }))]}
          />
          <Button
            disabled={unread === 0 || mark.isPending}
            onClick={() => mark.mutate({ all: true, workspace_id: workspaceId })}
          >
            {t('list.markAllRead')}
          </Button>
        </div>
      </div>
      {feed.isError ? (
        <p role="alert" className="text-[13px] text-danger-700 dark:text-danger-500">
          {t('list.error')}
        </p>
      ) : feed.isLoading ? null : items.length === 0 ? (
        <p className="text-[13px] text-ink-500">{unreadOnly ? t('list.emptyUnread') : t('list.empty')}</p>
      ) : (
        <div className="overflow-hidden rounded-xl border border-ink-100 dark:border-ink-800">
          <InboxList
            items={items}
            onToggleRead={(it: InboxItem) => mark.mutate({ ids: [it.id], read: !it.read })}
            onOpen={(it) => {
              if (!it.read) mark.mutate({ ids: [it.id] });
            }}
          />
        </div>
      )}
      {feed.hasNextPage && (
        <Button onClick={() => void feed.fetchNextPage()} disabled={feed.isFetchingNextPage}>
          {t('list.more')}
        </Button>
      )}
    </section>
  );
}
