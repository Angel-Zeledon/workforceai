import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import type { ReactNode } from 'react';
import type { ApprovalItem, InboxItem, InboxPreferences } from '@/api/inbox';

const listMock = vi.fn();
const unreadMock = vi.fn();
const markMock = vi.fn();
const prefsMock = vi.fn();
const savePrefsMock = vi.fn();
const watchesMock = vi.fn();
const watchMock = vi.fn();
const unwatchMock = vi.fn();
const entityMock = vi.fn();
const wsActivityMock = vi.fn();
const routesList = vi.fn();
const routesCreate = vi.fn();
const routesTest = vi.fn();
const approvalsList = vi.fn();
const approvalsAct = vi.fn();
const destinationsMock = vi.fn();

vi.mock('@/api/inbox', async (orig) => {
  const real = await orig<typeof import('@/api/inbox')>();
  return {
    ...real,
    inboxApi: {
      list: (...a: unknown[]) => listMock(...a),
      unreadCount: (...a: unknown[]) => unreadMock(...a),
      markRead: (...a: unknown[]) => markMock(...a),
      preferences: (...a: unknown[]) => prefsMock(...a),
      savePreferences: (...a: unknown[]) => savePrefsMock(...a),
      watches: (...a: unknown[]) => watchesMock(...a),
      watch: (...a: unknown[]) => watchMock(...a),
      unwatch: (...a: unknown[]) => unwatchMock(...a),
      entityActivity: (...a: unknown[]) => entityMock(...a),
      workspaceActivity: (...a: unknown[]) => wsActivityMock(...a),
      projectActivity: vi.fn(),
      routes: {
        list: (...a: unknown[]) => routesList(...a),
        create: (...a: unknown[]) => routesCreate(...a),
        patch: vi.fn(),
        remove: vi.fn(),
        test: (...a: unknown[]) => routesTest(...a),
      },
    },
    approvalsInboxApi: {
      list: (...a: unknown[]) => approvalsList(...a),
      act: (...a: unknown[]) => approvalsAct(...a),
    },
  };
});
vi.mock('@/api/endpoints', () => ({
  actionsApi: { destinations: (...a: unknown[]) => destinationsMock(...a) },
  billingApi: { get: () => Promise.resolve({ limits: { max_inbox_routes: 3 } }) },
}));

import { ActivityTimeline } from './ActivityTimeline';
import { ApprovalsInbox } from './ApprovalsInbox';
import { InboxBell } from './InboxBell';
import { InboxPreferences as PreferencesCard } from './InboxPreferences';
import { InboxRoutes } from './InboxRoutes';
import { FollowingList } from './FollowingList';
import { WatchButton } from './WatchButton';

function wrap(ui: ReactNode, path = '/workspaces/w1/runs') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/workspaces/:wsId/*" element={ui} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  );
}

const item = (over: Partial<InboxItem> = {}): InboxItem => ({
  id: 'i1',
  event_id: 'e1',
  workspace_id: 'w1',
  project_id: null,
  verb: 'run.failed',
  category: 'failure',
  severity: 'error',
  summary: 'Run failed: Churn',
  entity_kind: 'run',
  entity_id: 'r1',
  entity_name: 'Churn',
  link: '/runs/r1',
  actor: null,
  actor_label: 'scheduler',
  created_at: new Date().toISOString(),
  reason: 'owner',
  read: false,
  ...over,
});

beforeEach(() => {
  vi.clearAllMocks();
  unreadMock.mockResolvedValue(0);
  markMock.mockResolvedValue({ changed: 1, unread: 0 });
});

describe('<InboxBell>', () => {
  it('shows the unread number and opens the latest items', async () => {
    unreadMock.mockResolvedValue(3);
    listMock.mockResolvedValue({ items: [item()], unread: 3, next_before: null });
    const user = userEvent.setup();
    render(wrap(<InboxBell />));
    const bell = await screen.findByRole('button', { name: 'Notifications, 3 unread' });
    expect(screen.getByTestId('bell-badge')).toHaveTextContent('3');
    await user.click(bell);
    expect(await screen.findByText('Run failed')).toBeInTheDocument();
    const open = screen.getByRole('link', { name: 'Open the inbox' });
    expect(open).toHaveAttribute('href', '/workspaces/w1/inbox');
    expect(screen.getByRole('link', { name: 'Run failed' })).toHaveAttribute('href', '/runs/r1');
  });

  it('marks everything read and has no badge at zero', async () => {
    unreadMock.mockResolvedValue(2);
    listMock.mockResolvedValue({ items: [item(), item({ id: 'i2' })], unread: 2, next_before: null });
    const user = userEvent.setup();
    render(wrap(<InboxBell />));
    await user.click(await screen.findByRole('button', { name: 'Notifications, 2 unread' }));
    await user.click(await screen.findByRole('button', { name: 'Mark all as read' }));
    expect(markMock).toHaveBeenCalledWith({ all: true });
  });

  it('is quiet when there is nothing, and closes with Escape', async () => {
    listMock.mockResolvedValue({ items: [], unread: 0, next_before: null });
    const user = userEvent.setup();
    render(wrap(<InboxBell />));
    await user.click(await screen.findByRole('button', { name: 'Notifications' }));
    expect(screen.queryByTestId('bell-badge')).toBeNull();
    expect(await screen.findByText('You are all caught up.')).toBeInTheDocument();
    await user.keyboard('{Escape}');
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  });

  it('toggles one item to unread', async () => {
    listMock.mockResolvedValue({ items: [item({ read: true })], unread: 0, next_before: null });
    const user = userEvent.setup();
    render(wrap(<InboxBell />));
    await user.click(await screen.findByRole('button', { name: 'Notifications' }));
    await user.click(await screen.findByRole('button', { name: 'Mark as unread' }));
    expect(markMock).toHaveBeenCalledWith({ ids: ['i1'], read: false });
  });
});

const approval = (over: Partial<ApprovalItem> = {}): ApprovalItem => ({
  id: 'model_go_live:a1',
  kind: 'model_go_live',
  native_id: 'a1',
  title: 'Put a model in front of traffic: churn-v3',
  detail: 'ship it',
  state: 'pending',
  severity: 'info',
  requested_by: { id: 'u2', name: 'Eve', email: 'eve@example.com' },
  requested_at: new Date().toISOString(),
  entity_kind: 'deployment',
  entity_id: 'd1',
  link: '/deployments/d1',
  can_decide: true,
  mine: false,
  actions: [
    { action: 'approve', method: 'POST', path: '/model-approvals/a1/approve', body: {}, needs_reason: false },
    { action: 'reject', method: 'POST', path: '/model-approvals/a1/reject', body: {}, needs_reason: true },
  ],
  ...over,
});

describe('<ApprovalsInbox>', () => {
  const kinds = ['model_go_live', 'ownership_transfer'];

  it('lists every kind, approves in one click and asks a reason to reject', async () => {
    approvalsList.mockResolvedValue({
      items: [
        approval(),
        approval({
          id: 'ownership_transfer:t1',
          kind: 'ownership_transfer',
          native_id: 't1',
          title: 'Take ownership of Default',
          actions: [
            { action: 'approve', method: 'POST', path: '/workspace-transfers/t1/accept', body: {}, needs_reason: false },
            { action: 'reject', method: 'POST', path: '/workspace-transfers/t1/decline', body: {}, needs_reason: false },
          ],
        }),
        approval({ id: 'llm_consultation:c1', kind: 'llm_consultation', title: 'Waiting on someone', can_decide: false, mine: true }),
      ],
      counts: { model_go_live: 1 },
      to_decide: 2,
      errors: [],
      kinds,
    });
    approvalsAct.mockResolvedValue({});
    const user = userEvent.setup();
    render(wrap(<ApprovalsInbox workspaceId="w1" />));
    const rows = await screen.findAllByRole('listitem');
    expect(rows).toHaveLength(3);
    expect(screen.getByText('2 for you to decide')).toBeInTheDocument();
    expect(screen.getByText('Waiting for someone else')).toBeInTheDocument();
    // the transfer says Accept / Decline
    expect(within(rows[1]!).getByRole('button', { name: 'Accept' })).toBeInTheDocument();

    await user.click(within(rows[0]!).getByRole('button', { name: 'Approve' }));
    await waitFor(() => expect(approvalsAct).toHaveBeenCalledTimes(1));
    expect(approvalsAct.mock.calls[0]![0].path).toBe('/model-approvals/a1/approve');
    expect(approvalsAct.mock.calls[0]![1]).toEqual({});

    await user.click(within(rows[0]!).getByRole('button', { name: 'Reject' }));
    const dialog = await screen.findByRole('dialog');
    const confirm = within(dialog).getByRole('button', { name: 'Reject' });
    expect(confirm).toBeDisabled(); // a reason is needed
    await user.type(within(dialog).getByRole('textbox', { name: 'Reason' }), 'not yet');
    await user.click(confirm);
    await waitFor(() => expect(approvalsAct).toHaveBeenCalledTimes(2));
    expect(approvalsAct.mock.calls[1]![0].path).toBe('/model-approvals/a1/reject');
    expect(approvalsAct.mock.calls[1]![1]).toEqual({ reason: 'not yet' });
  });

  it('filters to what the person can decide and warns about kinds that could not be read', async () => {
    approvalsList.mockResolvedValue({
      items: [approval(), approval({ id: 'x:2', title: 'Not mine', can_decide: false })],
      counts: {},
      to_decide: 1,
      errors: ['agent_tool_call'],
      kinds,
    });
    const user = userEvent.setup();
    render(wrap(<ApprovalsInbox workspaceId="w1" />));
    expect(await screen.findByText('Not mine')).toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveTextContent('agent_tool_call');
    await user.click(screen.getByRole('checkbox', { name: 'Only what I can decide' }));
    expect(screen.queryByText('Not mine')).toBeNull();
  });

  it('says when nothing waits', async () => {
    approvalsList.mockResolvedValue({ items: [], counts: {}, to_decide: 0, errors: [], kinds });
    render(wrap(<ApprovalsInbox workspaceId="w1" />));
    expect(await screen.findByText('Nothing is waiting for a decision.')).toBeInTheDocument();
  });
});

describe('<ActivityTimeline>', () => {
  it('shows events with their actor and loads more', async () => {
    wsActivityMock
      .mockResolvedValueOnce({
        items: [
          { ...item(), id: 'e1', actor: { id: 'u1', name: 'Ana' }, actor_label: null },
        ],
        next_before: '2026-12-13T10:00:00+00:00',
      })
      .mockResolvedValueOnce({ items: [{ ...item(), id: 'e2', verb: 'run.succeeded', severity: 'info', summary: null }], next_before: null });
    const user = userEvent.setup();
    render(wrap(<ActivityTimeline workspaceId="w1" />));
    expect(await screen.findByText('Run failed')).toBeInTheDocument();
    expect(screen.getByText('by Ana')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Load more' }));
    expect(await screen.findByText('Run finished')).toBeInTheDocument();
    expect(wsActivityMock.mock.calls[1]![1].before).toBe('2026-12-13T10:00:00+00:00');
  });

  it('reads the timeline of one item', async () => {
    entityMock.mockResolvedValue({ items: [], next_before: null, watch: { watching: false, level: null, implicit: false }, workspace_id: 'w1' });
    render(wrap(<ActivityTimeline workspaceId="w1" entityKind="run" entityId="r1" hideTitle />));
    expect(await screen.findByText('Nothing has happened here yet.')).toBeInTheDocument();
    expect(entityMock).toHaveBeenCalledWith('run', 'r1', expect.objectContaining({ workspace_id: 'w1' }));
  });
});

describe('<WatchButton>', () => {
  const state = (over = {}) => ({ items: [], next_before: null, workspace_id: 'w1', watch: { watching: false, level: null, implicit: false, ...over } });

  it('follows and stops following', async () => {
    entityMock.mockResolvedValue(state());
    watchMock.mockResolvedValue({});
    const user = userEvent.setup();
    render(wrap(<WatchButton workspaceId="w1" entityKind="run" entityId="r1" entityName="Churn" />));
    await user.click(await screen.findByRole('button', { name: 'Follow' }));
    expect(watchMock).toHaveBeenCalledWith({ workspace_id: 'w1', entity_kind: 'run', entity_id: 'r1', entity_name: 'Churn', level: 'all' });
  });

  it('owners follow by default and can mute', async () => {
    entityMock.mockResolvedValue(state({ watching: true, level: 'all', implicit: true }));
    watchMock.mockResolvedValue({});
    const user = userEvent.setup();
    render(wrap(<WatchButton workspaceId="w1" entityKind="run" entityId="r1" />));
    expect(await screen.findByRole('button', { name: 'Following (you own it)' })).toBeDisabled();
    await user.selectOptions(screen.getByRole('combobox', { name: 'What to tell me' }), 'mute');
    expect(watchMock).toHaveBeenCalledWith(expect.objectContaining({ level: 'mute' }));
  });

  it('stops following', async () => {
    entityMock.mockResolvedValue(state({ watching: true, level: 'failures' }));
    unwatchMock.mockResolvedValue(undefined);
    const user = userEvent.setup();
    render(wrap(<WatchButton workspaceId="w1" entityKind="run" entityId="r1" />));
    await user.click(await screen.findByRole('button', { name: 'Following' }));
    expect(unwatchMock).toHaveBeenCalledWith('run', 'r1');
  });
});

describe('<FollowingList>', () => {
  it('lists what you follow and stops', async () => {
    watchesMock.mockResolvedValue([
      { id: 'w', workspace_id: 'w1', entity_kind: 'deployment', entity_id: 'd1', entity_name: 'churn-api', level: 'all', created_at: null },
    ]);
    unwatchMock.mockResolvedValue(undefined);
    const user = userEvent.setup();
    render(wrap(<FollowingList workspaceId="w1" />));
    expect(await screen.findByText('churn-api')).toBeInTheDocument();
    expect(screen.getByText('Endpoint')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Stop following' }));
    expect(unwatchMock).toHaveBeenCalledWith('deployment', 'd1');
  });

  it('explains the empty state', async () => {
    watchesMock.mockResolvedValue([]);
    render(wrap(<FollowingList workspaceId="w1" />));
    expect(await screen.findByText(/You do not follow anything yet/)).toBeInTheDocument();
  });
});

const prefs = (over: Partial<InboxPreferences> = {}): InboxPreferences => ({
  digest: 'off',
  categories: ['mention', 'approval', 'failure', 'request', 'watch', 'system'],
  email_enabled: true,
  channels: {
    mention: { in_app: true, email: true },
    approval: { in_app: true, email: true },
    failure: { in_app: true, email: true },
    request: { in_app: true, email: true },
    watch: { in_app: true, email: false },
    system: { in_app: true, email: false },
  },
  ...over,
});

describe('<InboxPreferences>', () => {
  it('switches a kind off in the app and changes the digest', async () => {
    prefsMock.mockResolvedValue(prefs({ digest: 'daily' }));
    savePrefsMock.mockResolvedValue(prefs({ digest: 'daily' }));
    const user = userEvent.setup();
    render(wrap(<PreferencesCard />));
    const sw = await screen.findByRole('switch', { name: 'Failures and alerts: In the app' });
    await user.click(sw);
    expect(savePrefsMock).toHaveBeenCalledWith({ channels: { failure: { in_app: false } } });
    await user.selectOptions(screen.getByRole('combobox'), 'instant');
    expect(savePrefsMock).toHaveBeenCalledWith({ digest: 'instant' });
  });

  it('disables the email switches while email is off and warns when the server has no email', async () => {
    prefsMock.mockResolvedValue(prefs({ email_enabled: false }));
    render(wrap(<PreferencesCard />));
    const email = await screen.findByRole('switch', { name: 'Mentions: By email' });
    expect(email).toBeDisabled();
    expect(screen.getByText(/Email is not set up on this server/)).toBeInTheDocument();
  });
});

describe('<InboxRoutes>', () => {
  it('only admins manage routes', () => {
    render(wrap(<InboxRoutes workspaceId="w1" isAdmin={false} />));
    expect(screen.getByText('Only workspace admins can manage routes.')).toBeInTheDocument();
    expect(routesList).not.toHaveBeenCalled();
  });

  it('adds a route to a destination and sends a test', async () => {
    routesList.mockResolvedValue([
      {
        id: 'r1', workspace_id: 'w1', name: 'Pager', destination: { id: 'd1', name: 'On-call', kind: 'pagerduty', enabled: true },
        categories: ['failure'], min_severity: 'error', enabled: true, sent_count: 2, last_sent_at: null, last_status: 'sent', last_error: null, created_at: null,
      },
    ]);
    destinationsMock.mockResolvedValue([{ id: 'd1', name: 'On-call', kind: 'pagerduty' }]);
    routesCreate.mockResolvedValue({});
    routesTest.mockResolvedValue({ status: 'sent', error_code: null });
    const user = userEvent.setup();
    render(wrap(<InboxRoutes workspaceId="w1" isAdmin />));
    expect(await screen.findByText('Pager')).toBeInTheDocument();
    expect(await screen.findByText('1 of 3 routes used')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Send a test' }));
    expect(await screen.findByText('Test message sent.')).toBeInTheDocument();

    await user.type(screen.getByRole('textbox', { name: 'Name' }), 'Chat');
    await user.selectOptions(screen.getByRole('combobox', { name: 'Destination' }), 'd1');
    await user.click(screen.getByRole('checkbox', { name: 'Failures and alerts' }));
    await user.click(screen.getByRole('button', { name: 'Add route' }));
    await waitFor(() => expect(routesCreate).toHaveBeenCalled());
    expect(routesCreate).toHaveBeenCalledWith('w1', { name: 'Chat', destination_id: 'd1', categories: ['failure'], min_severity: 'warning' });
  });

  it('says what to do when there is no destination', async () => {
    routesList.mockResolvedValue([]);
    destinationsMock.mockResolvedValue([]);
    render(wrap(<InboxRoutes workspaceId="w1" isAdmin />));
    expect(await screen.findByText(/There are no destinations yet/)).toBeInTheDocument();
  });
});
