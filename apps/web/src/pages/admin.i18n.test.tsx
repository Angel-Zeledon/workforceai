/**
 * No-raw-literal coverage for the admin namespace: workspace admin hub,
 * integrations, members, platform users (+ backup card), audit log, queues
 * and the worker-load card.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactElement } from 'react';
import { AdminIntegrations } from '@/pages/AdminIntegrations';
import { AdminWorkspace } from '@/pages/AdminWorkspace';
import { WorkspaceMembers } from '@/pages/WorkspaceMembers';
import { AdminUsers } from '@/pages/AdminUsers';
import { AuditLogViewer } from '@/pages/AuditLogViewer';
import { QueueAdmin } from '@/pages/QueueAdmin';
import { WorkerLoadCard } from '@/components/WorkerLoadCard';
import { useAuthStore } from '@/state/auth';
import { setLanguage } from '@/i18n';
import { expectNoRawLiterals, pseudo, renderPseudo } from '@/i18n/testing';

const m = vi.hoisted(() => ({
  llmSettings: vi.fn(),
  members: vi.fn(),
  workspace: vi.fn(),
  users: vi.fn(),
  audit: vi.fn(),
  queues: vi.fn(),
  workers: vi.fn(),
  system: vi.fn(),
  trials: vi.fn(),
}));

vi.mock('@/api/endpoints', () => ({
  llmApi: { getSettings: m.llmSettings },
  membersApi: {
    list: m.members,
    invite: vi.fn(),
    changeRole: vi.fn(),
    remove: vi.fn(),
  },
  workspacesApi: { get: m.workspace },
  adminApi: { listUsers: m.users, patchUser: vi.fn() },
  auditApi: { listAdmin: m.audit, listForWorkspace: vi.fn() },
  queueAdminApi: { queues: m.queues, workers: m.workers, system: m.system },
  runsApi: { trials: m.trials },
}));
// Owned by group D.
vi.mock('@/components/ModelLibrarySection', () => ({ ModelLibrarySection: () => null }));

const NOW = new Date().toISOString();
const ADMIN = {
  id: 'admin-id',
  email: 'admin@example.com',
  display_name: 'Ann Admin',
  is_active: true,
  is_superuser: true,
  created_at: NOW,
};
const MEMBERS = [
  { user_id: 'admin-id', email: 'admin@example.com', display_name: 'Ann Admin', role: 'admin', is_active: true, created_at: NOW },
  { user_id: 'bob-id', email: 'bob@example.com', display_name: null, role: 'data_scientist', is_active: false, created_at: NOW },
];
const LLM = { provider: 'anthropic', model_name: 'claude-x', has_api_key: true };

/** Locale-formatted dates and relative times are values, not copy. */
const DATES = [/[A-Z][a-z]{2} \d{1,2}, \d{4}(, \d{1,2}:\d{2} [AP]M)?/, /(\d+ \w+ ago|now|\w+ ago)/];

function at(el: ReactElement, path: string, route: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path={route} element={el} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  useAuthStore.setState({ accessToken: 'tok', refreshToken: null, user: ADMIN as never });
  m.llmSettings.mockResolvedValue(LLM);
  m.members.mockResolvedValue(MEMBERS);
  m.workspace.mockResolvedValue({ id: 'ws-1', name: 'Demo ws', description: null, created_at: NOW, created_by: 'admin-id' });
  m.users.mockResolvedValue({
    items: [
      { id: 'admin-id', email: 'admin@example.com', display_name: 'Ann Admin', is_superuser: true, is_active: true, workspace_count: 3, created_at: NOW },
      { id: 'bob-id', email: 'bob@example.com', display_name: null, is_superuser: false, is_active: true, workspace_count: 1, created_at: null },
    ],
    limit: 200,
    offset: 0,
  });
  m.queues.mockResolvedValue({
    queues: [{ name: 'default', queued: 2, running: 1, succeeded: 10, failed: 1, cancelled: 0, recent_throughput_1h: 4 }],
    as_of: NOW,
  });
  m.workers.mockResolvedValue({ workers: [{ worker_id: 'w-abc123', running_jobs: 1, last_lock_at: NOW }] });
  m.system.mockResolvedValue({
    runs_backend: 'redis',
    redis: { url: null, healthy: true, error: null },
    gpu: { available: true, count: 2, devices: ['NVIDIA A100'], source: 'nvidia-smi', error: null },
    worker_queues: ['cpu', 'gpu'],
  });
});

describe('admin: no raw literals', () => {
  it('integrations, with and without an LLM provider', async () => {
    const { unmount } = renderPseudo(at(<AdminIntegrations />, '/workspaces/ws-1/admin/integrations', '/workspaces/:wsId/admin/integrations'));
    await screen.findByText(pseudo('Manage'));
    expectNoRawLiterals(document.body, { allow: ['anthropic · claude-x'] });
    unmount();
    m.llmSettings.mockResolvedValue(null);
    renderPseudo(at(<AdminIntegrations />, '/workspaces/ws-1/admin/integrations', '/workspaces/:wsId/admin/integrations'));
    await screen.findByText(pseudo('Connect'));
    expectNoRawLiterals();
  });

  it('workspace admin hub', async () => {
    renderPseudo(at(<AdminWorkspace />, '/workspaces/ws-1/admin', '/workspaces/:wsId/admin'));
    await screen.findByText(pseudo('Key encrypted at rest'));
    expectNoRawLiterals(document.body, { allow: ['anthropic'] });
  });

  it('members as an admin (invite form, role labels) and read-only', async () => {
    useAuthStore.setState({ user: { ...ADMIN, is_superuser: false } as never });
    const { unmount } = renderPseudo(at(<WorkspaceMembers />, '/workspaces/ws-1/members', '/workspaces/:wsId/members'));
    await screen.findByText(pseudo('Invite an existing user'));
    await screen.findByText(pseudo('deactivated'));
    expect(screen.getAllByRole('option', { name: pseudo('Data scientist') }).length).toBeGreaterThan(0);
    expectNoRawLiterals(document.body, {
      allow: ['Demo ws', 'Ann Admin', 'admin@example.com', 'bob@example.com', ...DATES],
    });
    unmount();
    useAuthStore.setState({ user: { ...ADMIN, id: 'bob-id', is_superuser: false } as never });
    renderPseudo(at(<WorkspaceMembers />, '/workspaces/ws-1/members', '/workspaces/:wsId/members'));
    await screen.findByText(pseudo('Data scientist'));
    expectNoRawLiterals(document.body, {
      allow: ['Demo ws', 'Ann Admin', 'admin@example.com', 'bob@example.com', ...DATES],
    });
  });

  it('platform users with the backup card, and the forbidden state', async () => {
    const { unmount } = renderPseudo(at(<AdminUsers />, '/admin/users', '/admin/users'));
    await screen.findByText(pseudo('(you)'));
    expect(screen.getByText(pseudo('Backup & restore'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, {
      allow: ['Ann Admin', 'admin@example.com', 'bob@example.com', ...DATES],
    });
    unmount();
    useAuthStore.setState({ user: { ...ADMIN, is_superuser: false } as never });
    renderPseudo(at(<AdminUsers />, '/admin/users', '/admin/users'));
    expect(screen.getByText(pseudo('Superuser access required.'))).toBeInTheDocument();
    expectNoRawLiterals();
  });

  it('audit log: rows with an expanded payload, empty, and forbidden', async () => {
    m.audit.mockResolvedValue([
      {
        id: 'a-1',
        workspace_id: 'ws-1',
        user_id: 'admin-id',
        action: 'workspaces.create',
        method: 'POST',
        path: '/api/v1/workspaces',
        target_type: 'workspace',
        target_id: null,
        status_code: 201,
        payload: { name: 'Demo' },
        ip_address: '127.0.0.1',
        user_agent: 'vitest',
        created_at: NOW,
      },
      {
        id: 'a-2',
        workspace_id: null,
        user_id: null,
        action: 'auth.logout',
        method: 'DELETE',
        path: '/api/v1/auth/session',
        target_type: null,
        target_id: null,
        status_code: null,
        payload: null,
        ip_address: null,
        user_agent: null,
        created_at: NOW,
      },
    ]);
    const data = ['workspaces.create', 'auth.logout', 'POST', 'DELETE', '/api/v1/workspaces', '/api/v1/auth/session', 'admin-id', ...DATES];
    const first = renderPseudo(at(<AuditLogViewer />, '/admin/audit', '/admin/audit'));
    await userEvent.click(await screen.findByText('workspaces.create'));
    await userEvent.click(screen.getByText('auth.logout'));
    expect(screen.getByText(pseudo('(none)'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: data });
    first.unmount();

    m.audit.mockResolvedValue([]);
    const second = renderPseudo(at(<AuditLogViewer />, '/admin/audit', '/admin/audit'));
    await screen.findByText(pseudo('No matching audit rows.'));
    expectNoRawLiterals();
    second.unmount();

    useAuthStore.setState({ user: { ...ADMIN, is_superuser: false } as never });
    renderPseudo(at(<AuditLogViewer />, '/admin/audit', '/admin/audit'));
    expect(screen.getByRole('heading', { name: pseudo('Audit log') })).toBeInTheDocument();
    expect(screen.getByText('/workspaces/:id/audit')).toBeInTheDocument();
    expectNoRawLiterals();
  });

  it('queues and workers, loaded and empty', async () => {
    const data = ['redis', 'NVIDIA A100', 'nvidia-smi', 'cpu', 'gpu', 'default', 'w-abc123', ...DATES];
    const { unmount } = renderPseudo(at(<QueueAdmin />, '/admin/queues', '/admin/queues'));
    await screen.findByText('w-abc123');
    await screen.findByText(pseudo('2× devices'));
    expectNoRawLiterals(document.body, { allow: data });
    unmount();

    m.queues.mockResolvedValue({ queues: [], as_of: NOW });
    m.workers.mockResolvedValue({ workers: [] });
    m.system.mockResolvedValue({
      runs_backend: 'inline',
      redis: { url: null, healthy: false, error: null },
      gpu: { available: false, count: 0, devices: [], source: 'none', error: null },
      worker_queues: ['gpu'],
    });
    renderPseudo(at(<QueueAdmin />, '/admin/queues', '/admin/queues'));
    await screen.findByText(pseudo('No workers currently holding a lock'));
    await screen.findByText(pseudo('none detected'));
    expectNoRawLiterals(document.body, { allow: ['inline', 'gpu'] });
  });

  it('worker load card while running and after failures', async () => {
    const trial = (id: string, status: string, extra: object = {}) => ({
      id,
      model_id: `model_${id}`,
      status,
      duration_ms: null,
      rank: null,
      metrics: {},
      error: null,
      ...extra,
    });
    m.trials.mockResolvedValue({
      items: [
        trial('a', 'succeeded', { duration_ms: 2500, metrics: { AUC: 0.91234 } }),
        trial('b', 'running'),
        trial('c', 'queued'),
      ],
    });
    // formatDuration output ("2.5 s", "1m 05s") is a formatted value.
    const models = ['model_a', 'model_b', 'model_c', 'model_d', /AUC [\d.]+/, /[\d.,]+ m?s/, /\d+m \d+s/];
    const { unmount } = renderPseudo(at(<WorkerLoadCard runId="r1" />, '/', '/'));
    await screen.findByText(pseudo('Workers'));
    expect(screen.getByText('AUC 0.912')).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: models });
    unmount();

    m.trials.mockResolvedValue({
      items: [
        trial('a', 'succeeded', { duration_ms: 65000 }),
        trial('b', 'failed', { error: 'boom' }),
        trial('c', 'failed'),
        trial('d', 'cancelled'),
      ],
    });
    renderPseudo(at(<WorkerLoadCard runId="r2" />, '/', '/'));
    await screen.findByText(pseudo('2 trials failed'));
    expectNoRawLiterals(document.body, { allow: [...models, 'boom'] });
  });
});

describe('admin: Spanish', () => {
  it('renders the queue page in Spanish', async () => {
    await act(() => setLanguage('es'));
    render(at(<QueueAdmin />, '/admin/queues', '/admin/queues'));
    expect(await screen.findByRole('heading', { level: 1, name: 'Colas y workers' })).toBeInTheDocument();
    expect(await screen.findByText('Workers activos')).toBeInTheDocument();
  });
});
