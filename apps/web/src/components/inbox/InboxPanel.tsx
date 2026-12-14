import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { inboxApi, type InboxItem } from '@/api/inbox';
import { HOME_QUERY, HomeSection } from '@/pages/home/HomeWidgets';
import { InboxList } from './InboxList';

/** Unread items shown on the home page; the rest live on the inbox page. */
export const INBOX_PANEL_LIMIT = 5;

/**
 * The inbox block of the workspace home: the latest unread items, with
 * the same read/unread toggle as the bell. A 403 or an empty inbox shows
 * a short line instead of an error card.
 */
export function InboxPanel({ wsId }: { wsId: string }) {
  const { t } = useTranslation('inbox');
  const qc = useQueryClient();
  const latest = useQuery({
    queryKey: ['inbox', 'home', wsId],
    queryFn: () => inboxApi.list({ limit: INBOX_PANEL_LIMIT, unread: true }),
    ...HOME_QUERY,
  });
  const mark = useMutation({
    mutationFn: (body: { ids?: string[]; read?: boolean }) => inboxApi.markRead(body),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['inbox'] }),
  });
  const toggle = (it: InboxItem) => mark.mutate({ ids: [it.id], read: !it.read });
  const items = latest.data?.items ?? [];

  return (
    <HomeSection
      title={t('bell.label')}
      action={
        <Link to={`/workspaces/${wsId}/inbox`} className="text-[12px] font-medium text-accent-700 hover:underline dark:text-accent-400">
          {t('bell.openInbox')}
        </Link>
      }
    >
      {latest.isLoading ? (
        <p className="text-[12px] text-ink-500">{t('bell.loading')}</p>
      ) : latest.isError ? (
        <p className="text-[12px] text-ink-500">—</p>
      ) : items.length === 0 ? (
        <p className="text-[12px] text-ink-500">{t('bell.empty')}</p>
      ) : (
        <InboxList
          compact
          items={items}
          onToggleRead={toggle}
          onOpen={(it) => {
            if (!it.read) mark.mutate({ ids: [it.id] });
          }}
        />
      )}
    </HomeSection>
  );
}
