import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { AuditLogPanel } from './AuditLogViewer';
import { useAuthStore } from '@/state/auth';

const listAdminMock = vi.fn();

vi.mock('@/api/endpoints', () => ({
  auditApi: {
    listAdmin: (f: unknown) => listAdminMock(f),
    listForWorkspace: vi.fn(),
  },
}));

function wrap(ui: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={qc}>
      <MemoryRouter>{ui}</MemoryRouter>
    </QueryClientProvider>
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  // Default: signed-in as a superuser.
  useAuthStore.setState({
    accessToken: 'tok',
    refreshToken: null,
    user: {
      id: 'u-admin',
      email: 'admin@example.com',
      display_name: 'Admin',
      is_active: true,
      is_superuser: true,
      created_at: new Date().toISOString(),
    },
  });
});

const row = (n: number, extra: Record<string, unknown> = {}) => ({
  id: `r-${n}`,
  workspace_id: null,
  user_id: 'u-admin',
  user_email: null,
  action: `act.${n}`,
  method: 'POST',
  path: `/api/v1/x/${n}`,
  target_type: null,
  target_id: null,
  status_code: 200,
  payload: null,
  ip_address: null,
  user_agent: null,
  created_at: new Date().toISOString(),
  ...extra,
});

describe('<AuditLogPanel>', () => {
  it('lists rows + expands a row on click to show the scrubbed payload', async () => {
    listAdminMock.mockResolvedValue([
      {
        id: 'a-1',
        workspace_id: 'ws-1',
        user_id: 'u-admin',
        action: 'workspaces.create',
        method: 'POST',
        path: '/api/v1/workspaces',
        target_type: 'workspace',
        target_id: null,
        status_code: 201,
        payload: { name: 'Demo', password: '***REDACTED***' },
        ip_address: '127.0.0.1',
        user_agent: 'vitest',
        created_at: new Date().toISOString(),
      },
    ]);

    render(wrap(<AuditLogPanel />));
    await waitFor(() => expect(listAdminMock).toHaveBeenCalled());
    expect(await screen.findByText('workspaces.create')).toBeInTheDocument();

    // Click the row → expands to show payload.
    await userEvent.click(screen.getByText('workspaces.create'));
    // Payload panel rendered — the scrubbed password marker is there.
    expect(await screen.findByText(/REDACTED/)).toBeInTheDocument();
  });

  it('expands a row from the keyboard through a disclosure button', async () => {
    listAdminMock.mockResolvedValue([
      {
        id: 'a-2',
        workspace_id: 'ws-1',
        user_id: 'u-admin',
        action: 'secrets.delete',
        method: 'DELETE',
        path: '/api/v1/secrets/s1',
        target_type: 'secret',
        target_id: 's1',
        status_code: 204,
        payload: { reason: '***REDACTED***' },
        ip_address: '127.0.0.1',
        user_agent: 'vitest',
        created_at: new Date().toISOString(),
      },
    ]);
    const user = userEvent.setup();
    render(wrap(<AuditLogPanel />));
    const toggle = await screen.findByRole('button', { name: /Details for secrets\.delete/ });
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    toggle.focus();
    await user.keyboard('{Enter}');
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    const details = document.getElementById(toggle.getAttribute('aria-controls') ?? '');
    expect(details).toHaveTextContent(/REDACTED/);
    await user.keyboard(' ');
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByText(/REDACTED/)).not.toBeInTheDocument();
  });

  it('renders the forbidden message for a non-superuser and skips the API call', () => {
    useAuthStore.setState({
      accessToken: 'tok',
      refreshToken: null,
      user: {
        id: 'u-1',
        email: 'alice@example.com',
        display_name: 'Alice',
        is_active: true,
        is_superuser: false,
        created_at: new Date().toISOString(),
      },
    });
    render(wrap(<AuditLogPanel />));
    expect(
      screen.getByText(/superuser privilege required/i),
    ).toBeInTheDocument();
    expect(listAdminMock).not.toHaveBeenCalled();
  });

  it('filters after a pause in typing, without an Apply button', async () => {
    listAdminMock.mockResolvedValue([]);
    const user = userEvent.setup();
    render(wrap(<AuditLogPanel />));
    await waitFor(() => expect(listAdminMock).toHaveBeenCalled());
    expect(screen.queryByRole('button', { name: /apply/i })).not.toBeInTheDocument();
    await user.type(screen.getByLabelText(/^action/i), 'runs.create');
    await waitFor(() => {
      const last = listAdminMock.mock.calls.at(-1)?.[0];
      expect(last.action).toBe('runs.create');
      expect(last.offset).toBe(0);
    });
    // One request per settled value, not one per keystroke.
    const withAction = listAdminMock.mock.calls.filter(([f]) => f.action);
    expect(withAction).toHaveLength(1);
  });

  it('shows the actor email and a time-zone note', async () => {
    listAdminMock.mockResolvedValue([row(1, { user_email: 'ada@example.com' })]);
    render(wrap(<AuditLogPanel />));
    expect(await screen.findByText('ada@example.com')).toBeInTheDocument();
    expect(screen.getByText(/shown in your time zone/i)).toBeInTheDocument();
  });

  it('pages with the API offset and stops at the last page', async () => {
    const page1 = Array.from({ length: 26 }, (_, i) => row(i));
    listAdminMock.mockImplementation((f: { offset: number }) =>
      Promise.resolve(f.offset === 0 ? page1 : [row(100)]),
    );
    const user = userEvent.setup();
    render(wrap(<AuditLogPanel />));
    await screen.findByText('act.0');
    expect(screen.queryByText('act.25')).not.toBeInTheDocument();
    expect(listAdminMock.mock.calls[0][0]).toMatchObject({ limit: 26, offset: 0 });
    await user.click(screen.getByRole('button', { name: /next page/i }));
    await screen.findByText('act.100');
    expect(listAdminMock.mock.calls.at(-1)?.[0]).toMatchObject({ offset: 25 });
    expect(screen.getByRole('button', { name: /next page/i })).toBeDisabled();
    await user.click(screen.getByRole('button', { name: /previous page/i }));
    await screen.findByText('act.0');
  });
});
