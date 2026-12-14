import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

const listMock = vi.fn();
vi.mock('@/api/inbox', () => ({
  approvalsInboxApi: { list: (...a: unknown[]) => listMock(...a) },
}));
vi.mock('@/hooks/useWorkspaceAccess', () => ({ useWorkspaceAccess: () => ({ isAdmin: true, canWrite: true, role: 'admin' }) }));
vi.mock('@/components/inbox/InboxFeed', () => ({ InboxFeed: ({ workspaceId }: { workspaceId: string }) => <div>feed of {workspaceId}</div> }));
vi.mock('@/components/inbox/ApprovalsInbox', () => ({ ApprovalsInbox: () => <div>approvals body</div> }));
vi.mock('@/components/inbox/ActivityTimeline', () => ({ ActivityTimeline: () => <div>activity body</div> }));
vi.mock('@/components/inbox/FollowingList', () => ({ FollowingList: () => <div>following body</div> }));
vi.mock('@/components/inbox/InboxPreferences', () => ({ InboxPreferences: () => <div>prefs body</div> }));
vi.mock('@/components/inbox/InboxRoutes', () => ({ InboxRoutes: ({ isAdmin }: { isAdmin: boolean }) => <div>routes admin={String(isAdmin)}</div> }));

import { Inbox } from './Inbox';

function page(path = '/workspaces/w1/inbox') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/workspaces/:wsId/inbox" element={<Inbox />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  listMock.mockResolvedValue({ items: [], counts: {}, to_decide: 2, errors: [], kinds: [] });
});

describe('<Inbox> page', () => {
  it('opens on the inbox tab and shows how many approvals wait for you', async () => {
    render(page());
    expect(await screen.findByText('feed of w1')).toBeInTheDocument();
    const tab = await screen.findByRole('tab', { name: /Approvals/ });
    expect(tab).toHaveTextContent('2');
  });

  it('switches tabs through the URL and passes admin to the routes card', async () => {
    const user = userEvent.setup();
    render(page());
    await user.click(await screen.findByRole('tab', { name: /Approvals/ }));
    expect(await screen.findByText('approvals body')).toBeInTheDocument();
    await user.click(screen.getByRole('tab', { name: 'Activity' }));
    expect(await screen.findByText('activity body')).toBeInTheDocument();
    await user.click(screen.getByRole('tab', { name: 'Following' }));
    expect(await screen.findByText('following body')).toBeInTheDocument();
    await user.click(screen.getByRole('tab', { name: 'Settings' }));
    expect(await screen.findByText('prefs body')).toBeInTheDocument();
    expect(screen.getByText('routes admin=true')).toBeInTheDocument();
  });

  it('opens a tab named in the URL', async () => {
    render(page('/workspaces/w1/inbox?tab=following'));
    expect(await screen.findByText('following body')).toBeInTheDocument();
  });
});
