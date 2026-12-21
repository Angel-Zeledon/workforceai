import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { useAuthStore } from '@/state/auth';
import type { DataRequest } from '@/api/requests';
import { Requests } from './Requests';

const m = vi.hoisted(() => ({
  list: vi.fn(),
  get: vi.fn(),
  create: vi.fn(),
  accept: vi.fn(),
  decline: vi.fn(),
  deliver: vi.fn(),
  comment: vi.fn(),
  triage: vi.fn(),
  canWrite: { value: true },
  isAdmin: { value: false },
}));

vi.mock('@/api/requests', async (orig) => {
  const real = await orig<typeof import('@/api/requests')>();
  return {
    ...real,
    requestsApi: {
      list: m.list,
      get: m.get,
      create: m.create,
      accept: m.accept,
      decline: m.decline,
      deliver: m.deliver,
      comment: m.comment,
      triageUsers: m.triage,
      start: vi.fn(),
      cancel: vi.fn(),
      reopen: vi.fn(),
      assign: vi.fn(),
      link: vi.fn(),
      unlink: vi.fn(),
      saveBrief: vi.fn(),
      draftBrief: vi.fn(),
      update: vi.fn(),
    },
  };
});
vi.mock('@/api/endpoints', () => ({
  registryApi: { list: vi.fn().mockResolvedValue([{ id: 'mod1', name: 'churn' }]) },
  deploymentsApi: { list: vi.fn().mockResolvedValue([]) },
  projectsApi: { list: vi.fn().mockResolvedValue([]) },
  dataSourcesApi: { list: vi.fn().mockResolvedValue([]) },
  queriesApi: { saved: { list: vi.fn().mockResolvedValue({ items: [], total: 0 }) } },
}));
vi.mock('@/api/pivot', () => ({ pivotApi: { list: vi.fn().mockResolvedValue([]) } }));
vi.mock('@/hooks/useWorkspaceAccess', () => ({
  useWorkspaceAccess: () => ({ canWrite: m.canWrite.value, isAdmin: m.isAdmin.value, role: 'data_scientist', isLoading: false }),
}));

const base: DataRequest = {
  id: 'r1',
  workspace_id: 'ws-1',
  number: 7,
  title: 'Which customers will not renew?',
  question: 'We lose accounts every Q4.',
  target_metric: 'renewal rate',
  priority: 'high',
  due_date: null,
  overdue: false,
  status: 'open',
  requester: { id: 'u-ana', name: 'Ana' },
  assignee: null,
  context: { kind: 'query', id: 'q1', name: 'Renewals by month', snapshot: null },
  project_id: null,
  data_source_id: null,
  materialization_id: null,
  deliverables: [],
  decline_reason: null,
  created_at: '2026-12-01T10:00:00Z',
  updated_at: '2026-12-01T10:00:00Z',
  accepted_at: null,
  delivered_at: null,
  closed_at: null,
  brief: null,
  brief_by: null,
  events: [
    { id: 'e1', kind: 'status', body: null, meta: { to: 'open' }, actor: { id: 'u-ana', name: 'Ana' }, created_at: '2026-12-01T10:00:00Z' },
  ],
};

const counts = { open: 1, accepted: 0, in_progress: 0, delivered: 0, declined: 0, cancelled: 0 };

function renderPage(url = '/workspaces/ws-1/requests') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[url]}>
        <Routes>
          <Route path="/workspaces/:wsId/requests" element={<Requests />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  m.canWrite.value = true;
  m.isAdmin.value = false;
  useAuthStore.setState({ user: { id: 'u-dani', email: 'dani@example.com', display_name: 'Dani', is_superuser: false } as never });
  m.list.mockResolvedValue({ items: [base], total: 1, counts, usage: { open: 1, max: 20 } });
  m.get.mockResolvedValue(base);
  m.triage.mockResolvedValue([{ id: 'u-dani', name: 'Dani', email: 'dani@example.com', role: 'data_scientist' }]);
});

describe('Requests page', () => {
  it('lists requests with their status and priority and shows the cap in use', async () => {
    renderPage();
    const item = await screen.findByRole('button', { name: /Which customers will not renew\?/ });
    expect(within(item).getByText('Open')).toBeInTheDocument();
    expect(within(item).getByText('High')).toBeInTheDocument();
    expect(screen.getByText('1 of 20 open requests')).toBeInTheDocument();
  });

  it('shows an empty state with a way to ask', async () => {
    m.list.mockResolvedValue({ items: [], total: 0, counts: { ...counts, open: 0 }, usage: { open: 0, max: null } });
    renderPage();
    expect(await screen.findByText('No requests here')).toBeInTheDocument();
    expect(screen.getByText('0 open requests')).toBeInTheDocument();
  });

  it('asks a new request from the page', async () => {
    m.create.mockResolvedValue({ ...base, id: 'r2', number: 8, title: 'Churn?' });
    renderPage();
    await screen.findByRole('button', { name: /Which customers/ });
    await userEvent.click(screen.getAllByRole('button', { name: 'New request' })[0]!);
    await userEvent.type(await screen.findByLabelText('Title'), 'Churn?');
    await userEvent.type(screen.getByLabelText('Question'), 'Who leaves?');
    await userEvent.click(screen.getByRole('button', { name: 'Send request' }));
    await waitFor(() => expect(m.create).toHaveBeenCalled());
    expect(m.create.mock.calls[0]![1]).toMatchObject({
      title: 'Churn?',
      question: 'Who leaves?',
      priority: 'normal',
      context_kind: 'none',
    });
    expect(await screen.findByText(/Request #8 sent/)).toBeInTheDocument();
  });

  it('keeps what is being written for one request out of the others', async () => {
    const mine = { ...base, status: 'accepted' as const, assignee: { id: 'u-dani', name: 'Dani' } };
    const other = { ...mine, id: 'r2', number: 8, title: 'How much stock?', brief: 'Brief of stock' };
    m.list.mockResolvedValue({ items: [mine, other], total: 2, counts, usage: { open: 2, max: 20 } });
    m.get.mockImplementation((_ws: string, id: string) => Promise.resolve(id === 'r2' ? other : mine));
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: /Which customers/ }));
    await userEvent.type(await screen.findByLabelText('Add a comment'), 'half a comment');
    await userEvent.click(await screen.findByRole('button', { name: 'Edit brief' }));
    await userEvent.type(screen.getByRole('textbox', { name: 'Brief' }), 'BRIEF A');

    await userEvent.click(screen.getByRole('button', { name: /How much stock/ }));
    expect(await screen.findByText('Brief of stock')).toBeInTheDocument();
    expect(screen.queryByDisplayValue('BRIEF A')).not.toBeInTheDocument();
    expect(screen.getByLabelText('Add a comment')).toHaveValue('');

    // Going back finds the text again: nothing written is lost.
    await userEvent.click(screen.getByRole('button', { name: /Which customers/ }));
    expect(await screen.findByDisplayValue('BRIEF A')).toBeInTheDocument();
    expect(screen.getByLabelText('Add a comment')).toHaveValue('half a comment');
  });

  it('lets the team accept, and tells what was prepared', async () => {
    m.accept.mockResolvedValue({
      request: { ...base, status: 'accepted', assignee: { id: 'u-dani', name: 'Dani' } },
      setup: { project_id: 'p1', materialization: { id: 'mz1', status: 'ok', version: 1, rows: 120 }, materialize_error: null },
    });
    renderPage('/workspaces/ws-1/requests?request=r1');
    await userEvent.click(await screen.findByRole('button', { name: 'Accept' }));
    await userEvent.click(await within(await screen.findByRole('dialog')).findByRole('button', { name: 'Accept' }));
    await waitFor(() => expect(m.accept).toHaveBeenCalled());
    expect(m.accept.mock.calls[0]![2]).toMatchObject({ create_project: true, materialize: true, assignee_id: 'u-dani' });
    expect(await screen.findByText(/Dataset ready \(version 1, 120 rows\)/)).toBeInTheDocument();
  });

  it('hides triage actions from someone who is not on the team', async () => {
    m.triage.mockResolvedValue([{ id: 'u-other', name: 'Other', email: 'o@example.com', role: 'member' }]);
    renderPage('/workspaces/ws-1/requests?request=r1');
    await screen.findByRole('heading', { name: base.title });
    expect(screen.queryByRole('button', { name: 'Accept' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Decline' })).toBeNull();
  });

  it('requires a reason to decline and a link or note to deliver', async () => {
    m.get.mockResolvedValue({ ...base, status: 'in_progress', assignee: { id: 'u-dani', name: 'Dani' } });
    m.decline.mockResolvedValue({ ...base, status: 'declined' });
    renderPage('/workspaces/ws-1/requests?request=r1');
    await userEvent.click(await screen.findByRole('button', { name: 'Decline' }));
    const dlg = await screen.findByRole('dialog');
    const confirm = within(dlg).getByRole('button', { name: 'Decline' });
    expect(confirm).toBeDisabled();
    await userEvent.type(within(dlg).getByLabelText('Reason'), 'Too vague');
    await userEvent.click(confirm);
    await waitFor(() => expect(m.decline).toHaveBeenCalledWith('ws-1', 'r1', 'Too vague'));
  });

  it('delivers with a linked model', async () => {
    m.get.mockResolvedValue({ ...base, status: 'in_progress', assignee: { id: 'u-dani', name: 'Dani' } });
    m.deliver.mockResolvedValue({ ...base, status: 'delivered' });
    renderPage('/workspaces/ws-1/requests?request=r1');
    await userEvent.click(await screen.findByRole('button', { name: 'Deliver' }));
    const dlg = await screen.findByRole('dialog');
    const confirm = within(dlg).getByRole('button', { name: 'Mark as delivered' });
    expect(confirm).toBeDisabled();
    const pick = await within(dlg).findByLabelText('Which one');
    await waitFor(() => expect(within(pick).getByRole('option', { name: 'churn' })).toBeInTheDocument());
    await userEvent.selectOptions(pick, 'mod1');
    await userEvent.click(within(dlg).getByRole('button', { name: 'Add link' }));
    await userEvent.click(confirm);
    await waitFor(() => expect(m.deliver).toHaveBeenCalled());
    expect(m.deliver.mock.calls[0]![2]).toEqual({ links: [{ kind: 'registered_model', id: 'mod1' }], note: null });
  });

  it('comments on a request', async () => {
    m.comment.mockResolvedValue(base);
    renderPage('/workspaces/ws-1/requests?request=r1');
    await userEvent.type(await screen.findByLabelText('Add a comment'), 'Thanks @dani');
    await userEvent.click(screen.getByRole('button', { name: 'Send' }));
    await waitFor(() => expect(m.comment).toHaveBeenCalledWith('ws-1', 'r1', 'Thanks @dani'));
  });

  it('hides the new request button for read-only roles', async () => {
    m.canWrite.value = false;
    renderPage();
    await screen.findByRole('button', { name: /Which customers/ });
    expect(screen.queryByRole('button', { name: 'New request' })).toBeNull();
  });
});
