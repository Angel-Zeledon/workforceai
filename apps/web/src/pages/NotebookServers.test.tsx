import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { NotebookServers, splitKeys } from './NotebookServers';

const m = vi.hoisted(() => ({
  sizes: vi.fn(),
  usage: vi.fn(),
  list: vi.fn(),
  start: vi.fn(),
  stop: vi.fn(),
  open: vi.fn(),
  connect: vi.fn(),
  agents: vi.fn(),
}));
vi.mock('@/api/notebookServers', () => ({
  notebookServersApi: { sizes: m.sizes, usage: m.usage, list: m.list, start: m.start, stop: m.stop, open: m.open, connect: m.connect },
}));
vi.mock('@/api/endpoints', () => ({ computeAgentsApi: { list: m.agents } }));

function ApiError(status: number, detail: string, extra: { code: string; params: Record<string, unknown> }) {
  return { response: { status, data: { detail, ...extra } } };
}

const SIZES = {
  sizes: [
    { name: 'small', cpu: 2, memory_mb: 4096, gpu: 0, label: 'Small', available: true, reason: null },
    { name: 'gpu', cpu: 8, memory_mb: 32768, gpu: 1, label: 'GPU', available: false, reason: 'plan_gpu' },
  ],
  flavors: ['jupyterlab', 'code-server'],
  idle: { default: 3600, min: 300, max: 28800 },
};
const USAGE = { servers_active: 1, servers_cap: 1, hours_used: 3, hours_cap: 10, runs_used: 0, runs_cap: 5 };
const SERVER = {
  id: 's1', workspace_id: 'w1', user_id: 'u1', name: 'n', status: 'running', runtime: 'agent',
  flavor: 'jupyterlab', size: 'small', cpu: 2, memory_mb: 4096, gpu: 0, access: 'full',
  agent_id: 'a1', agent_name: 'agent-1', home_volume: 'v', idle_timeout_seconds: 3600,
  idle_for_seconds: 0, idle_stop_in_seconds: 1800, started_at: null, stopped_at: null,
  stop_reason: null, connected: true, error: null, created_at: null,
};

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/workspaces/w1/notebook-servers']}>
        <Routes>
          <Route path="/workspaces/:wsId/notebook-servers" element={<NotebookServers />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  Object.values(m).forEach((f) => f.mockReset());
  m.sizes.mockResolvedValue(SIZES);
  m.usage.mockResolvedValue(USAGE);
  m.list.mockResolvedValue([]);
  m.agents.mockResolvedValue([{ id: 'a1', name: 'agent-1', status: 'online' }]);
  m.connect.mockRejectedValue(new Error('not mocked'));
});

const KEY = 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIFakeFakeFakeFakeFakeFake me@laptop';
const CONNECT = {
  server_id: 's1',
  status: 'running',
  flavor: 'jupyterlab',
  vscode: { available: false, reason_code: 'notebook_flavor_not_code_server' },
  ssh: {
    enabled: true,
    available: true,
    reason_code: null,
    user: 'jovyan',
    host_alias: 'mymlflow-s1',
    proxy_command: 'mymlflow ssh-proxy s1',
    ssh_config: 'Host mymlflow-s1\n    ProxyCommand mymlflow ssh-proxy s1\n',
    vscode_remote_uri: 'vscode://vscode-remote/ssh-remote+mymlflow-s1/home/jovyan/work',
  },
  open_endpoint: '/notebook-servers/s1/open',
};

describe('NotebookServers', () => {
  it('renders sizes, flavors and usage against the caps', async () => {
    renderPage();
    expect(await screen.findByRole('heading', { name: 'Notebook servers' })).toBeInTheDocument();
    expect(await screen.findByRole('radio', { name: /Small/ })).toBeInTheDocument();
    expect(await screen.findByText('3h of 10h')).toBeInTheDocument();
    expect(screen.getByText(/Evaluation accounts have these caps/)).toBeInTheDocument();
  });

  it('disables an unavailable size and shows why', async () => {
    renderPage();
    // Every size's description now says how many GPUs it has, so find the one that is off.
    await screen.findByRole('radio', { name: /Small/ });
    const off = screen.getAllByRole('radio').filter((r) => r.hasAttribute('disabled'));
    expect(off).toHaveLength(1);
    expect(off[0]).toHaveTextContent(/GPU/);
    expect(screen.getByText('GPUs are not part of your plan.')).toBeInTheDocument();
  });

  it('starts a server with the chosen options', async () => {
    m.start.mockResolvedValue({ ...SERVER, status: 'pending' });
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'Start server' }));
    await waitFor(() => expect(m.start).toHaveBeenCalled());
    expect(m.start.mock.calls[0][1]).toMatchObject({ size: 'small', flavor: 'jupyterlab', access: 'full', idle_timeout_seconds: 3600 });
  });

  it('links to compute agents on notebook_no_agent', async () => {
    m.start.mockRejectedValue(
      ApiError(409, 'no agent', { code: 'notebook_no_agent', params: {} }),
    );
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'Start server' }));
    const link = await screen.findByRole('link', { name: 'Add a compute agent' });
    expect(link).toHaveAttribute('href', '/workspaces/w1/settings/compute');
  });

  it('renders a limit error from the server', async () => {
    m.start.mockRejectedValue(
      ApiError(402, 'cap', { code: 'notebook_server_limit', params: { limit: 1 } }),
    );
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'Start server' }));
    const alert = await screen.findByRole('alert');
    expect(alert.textContent?.length).toBeGreaterThan(0);
  });

  it('opens a running server in a new tab with noopener', async () => {
    m.list.mockResolvedValue([SERVER]);
    m.open.mockResolvedValue({ url: 'https://nb.example/enter?t=1', expires_in: 60, origin: 'https://nb.example' });
    const spy = vi.spyOn(window, 'open').mockReturnValue(null);
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'Open' }));
    await waitFor(() => expect(spy).toHaveBeenCalledWith('https://nb.example/enter?t=1', '_blank', 'noopener'));
    expect(screen.getByTestId('server-status')).toHaveTextContent('Running');
    spy.mockRestore();
  });

  it('explains when the feature is disabled', async () => {
    m.sizes.mockRejectedValue(ApiError(404, 'off', { code: 'notebook_servers_disabled', params: {} }));
    renderPage();
    expect(await screen.findByText('Notebook servers are not enabled')).toBeInTheDocument();
  });

  it('splits SSH keys one per line and ignores blanks', () => {
    expect(splitKeys('')).toBeUndefined();
    expect(splitKeys(`\n${KEY}\n\n  ${KEY}2  \n`)).toEqual([KEY, `${KEY}2`]);
  });

  it('sends the pasted SSH keys when starting', async () => {
    m.start.mockResolvedValue({ ...SERVER, status: 'pending' });
    renderPage();
    await userEvent.type(await screen.findByLabelText(/^SSH public keys \(optional\)/), KEY);
    await userEvent.click(screen.getByRole('button', { name: 'Start server' }));
    await waitFor(() => expect(m.start).toHaveBeenCalled());
    expect(m.start.mock.calls[0][1].ssh_public_keys).toEqual([KEY]);
  });

  it('describes each flavor under the selector', async () => {
    renderPage();
    expect(await screen.findByText(/Notebooks, terminal and files in the browser/)).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText(/^Editor/), 'code-server');
    expect(screen.getByText(/VS Code in the browser \(open source code-server\)/)).toBeInTheDocument();
  });

  it('shows the SSH connect panel of a running server', async () => {
    m.list.mockResolvedValue([{ ...SERVER, ssh_enabled: true }]);
    m.connect.mockResolvedValue(CONNECT);
    renderPage();
    expect(await screen.findByText('Connect your editor')).toBeInTheDocument();
    expect(await screen.findByDisplayValue('mymlflow ssh s1')).toBeInTheDocument();
    expect(screen.getByText(/pick mymlflow-s1/)).toBeInTheDocument();
  });

  it('explains why SSH is not available', async () => {
    m.list.mockResolvedValue([SERVER]);
    m.connect.mockResolvedValue({
      ...CONNECT,
      ssh: { ...CONNECT.ssh, enabled: false, available: false, reason_code: 'notebook_ssh_not_enabled' },
    });
    renderPage();
    expect(await screen.findByText(/SSH is off for this server/)).toBeInTheDocument();
  });

  it('offers Open in VS Code (browser) on a code-server server', async () => {
    m.list.mockResolvedValue([{ ...SERVER, flavor: 'code-server' }]);
    m.connect.mockResolvedValue({ ...CONNECT, flavor: 'code-server', vscode: { available: true, reason_code: null } });
    renderPage();
    expect(await screen.findByRole('button', { name: 'Open in VS Code (browser)' })).toBeEnabled();
  });
});
