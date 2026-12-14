/**
 * Inbox: what needs you (mentions, approvals, failures), the approvals waiting in the workspace,
 * what changed, what you follow, and your notification settings.
 */
import { useQuery } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { approvalsInboxApi } from '@/api/inbox';
import { ActivityTimeline } from '@/components/inbox/ActivityTimeline';
import { ApprovalsInbox } from '@/components/inbox/ApprovalsInbox';
import { FollowingList } from '@/components/inbox/FollowingList';
import { InboxFeed } from '@/components/inbox/InboxFeed';
import { InboxPreferences } from '@/components/inbox/InboxPreferences';
import { InboxRoutes } from '@/components/inbox/InboxRoutes';
import { PageHeader } from '@/components/ui/PageHeader';
import { Tabs } from '@/components/ui/Tabs';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { useUrlTab } from '@/nav/useUrlTab';

type TabId = 'inbox' | 'approvals' | 'activity' | 'following' | 'settings';

export function Inbox() {
  const { wsId = '' } = useParams<{ wsId: string }>();
  const { t } = useTranslation('inbox');
  const { isAdmin } = useWorkspaceAccess(wsId);
  // The count on the Approvals tab: what is waiting for this person to decide.
  const approvals = useQuery({
    queryKey: ['approvals-inbox', wsId, ''],
    queryFn: () => approvalsInboxApi.list(wsId),
    enabled: !!wsId,
    retry: false,
  });
  const toDecide = approvals.data?.to_decide ?? 0;

  const tab = useUrlTab<TabId>({
    tabs: [
      { value: 'inbox', label: t('tabs.inbox') },
      { value: 'approvals', label: t('tabs.approvals'), badge: toDecide > 0 ? toDecide : undefined },
      { value: 'activity', label: t('tabs.activity') },
      { value: 'following', label: t('tabs.following') },
      { value: 'settings', label: t('tabs.settings') },
    ],
    'aria-label': t('title'),
  });

  return (
    <div className="space-y-6">
      <PageHeader title={t('title')} meta={<span>{t('subtitle')}</span>} tabs={<Tabs {...tab.tabsProps} />} />
      <div {...tab.panelProps}>
        {tab.value === 'inbox' && <InboxFeed workspaceId={wsId} />}
        {tab.value === 'approvals' && <ApprovalsInbox workspaceId={wsId} />}
        {tab.value === 'activity' && <ActivityTimeline workspaceId={wsId} />}
        {tab.value === 'following' && <FollowingList workspaceId={wsId} />}
        {tab.value === 'settings' && (
          <div className="space-y-10">
            <InboxPreferences />
            <InboxRoutes workspaceId={wsId} isAdmin={isAdmin} />
          </div>
        )}
      </div>
    </div>
  );
}
