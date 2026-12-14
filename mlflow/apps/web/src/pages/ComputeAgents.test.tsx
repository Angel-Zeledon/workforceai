import { describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ComputeAgent } from '@/api/types';
import { ComputeAgents } from './ComputeAgents';
import { ComputeTargetPicker } from '@/components/ComputeTargetPicker';

const listMock = vi.fn();
const createMock = vi.fn();
const rotateMock = vi.fn();
const revokeMock = vi.fn();

vi.mock('@/api/endpoints', () => ({
  computeAgentsApi: {
    list: () => listMock(),
    create: (ws: string, name: string) => createMock(ws, name),
    rotate: (ws: string, id: string) => rotateMock(ws, id),
    revoke: (ws: string, id: string) => revokeMock(ws, id),
  },
}));

function agent(over: Partial<ComputeAgent> = {}): ComputeAgent {
  return {
    id: 'a1',
    workspace_id: 'ws-1',
    name: 'GPU box',
    status: 'online',
    token_prefix: 'mlfa_abc123',
    last_seen_at: '2026-11-30T10:00:00Z',
    created_at: '2026-11-29T10:00:00Z',
    token_rotated_at: null,
    revoked_at: null,
    version: '1.0',
    os: 'Linux',
    hostname: 'box',
    cpu_count: 16,
    ram_gb: 62.7,
    gpus: [{ name: 'RTX 4090', memory_gb: 24 }],
    frameworks: { torch: true },
    has_gpu: true,
    active_jobs: 0,
    capabilities: [],
    advertise_addr: null,
    ...over,
  };
}

function wrap(ui: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/workspaces/ws-1/settings/compute']}>
        <Routes>
          <Route path="/workspaces/:wsId/settings/compute" element={ui} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  );
}

describe('<ComputeAgents>', () => {
  it('lists agents with status and the hardware they reported', async () => {
    listMock.mockResolvedValue([agent(), agent({ id: 'a2', name: 'Old', status: 'revoked', revoked_at: '2026-11-30T09:00:00Z' })]);
    render(wrap(<ComputeAgents />));
    expect(await screen.findByText('GPU box')).toBeInTheDocument();
    expect(screen.getByText('Online')).toBeInTheDocument();
    expect(screen.getByText(/16 CPU · 63 GB RAM · RTX 4090/)).toBeInTheDocument();
    expect(screen.getByText('Removed')).toBeInTheDocument();
    // a removed machine offers no actions
    const li = screen.getByText('Old').closest('li') as HTMLElement;
    expect(within(li).queryByRole('button')).toBeNull();
  });

  it('shows what each machine can run and its address for other machines', async () => {
    listMock.mockResolvedValue([
      agent({ capabilities: ['trial', 'custom_train', 'pkg_serve', 'future_kind'], advertise_addr: '10.0.0.5' }),
      agent({ id: 'a2', name: 'Old agent', capabilities: [], advertise_addr: null }),
    ]);
    render(wrap(<ComputeAgents />));
    const li = (await screen.findByText('GPU box')).closest('li') as HTMLElement;
    expect(within(li).getByText('Can run')).toBeInTheDocument();
    expect(within(li).getByText('AutoML training')).toBeInTheDocument();
    expect(within(li).getByText('Training jobs')).toBeInTheDocument();
    expect(within(li).getByText('Model serving')).toBeInTheDocument();
    expect(within(li).getByText('future_kind')).toBeInTheDocument();
    expect(within(li).getByText('Address for other machines: 10.0.0.5')).toBeInTheDocument();
    const old = screen.getByText('Old agent').closest('li') as HTMLElement;
    expect(within(old).queryByText('Can run')).not.toBeInTheDocument();
  });

  it('shows the command with the token once after adding a machine', async () => {
    listMock.mockResolvedValue([]);
    createMock.mockResolvedValue({
      ...agent({ name: 'Laptop', status: 'offline' }),
      token: 'mlfa_secret',
      command: 'docker run --env-file mlflow-agent.env mlfa_secret mlflow-es/api agent',
      command_windows: 'icacls mlflow-agent.env mlfa_secret',
      env_file: 'MLFLOW_AGENT_TOKEN=mlfa_secret',
    });
    const user = userEvent.setup();
    render(wrap(<ComputeAgents />));
    expect(await screen.findByText(/no machines yet/i)).toBeInTheDocument();
    await user.type(screen.getByLabelText(/name of the machine/i), 'Laptop');
    await user.click(screen.getByRole('button', { name: 'Add machine' }));
    expect(await screen.findByText(/docker run --env-file mlflow-agent.env mlfa_secret/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Windows' }));
    expect(screen.getByText(/icacls mlflow-agent.env/)).toBeInTheDocument();
    expect(createMock).toHaveBeenCalledWith('ws-1', 'Laptop');
    await user.click(screen.getByRole('button', { name: 'I have run it' }));
    expect(screen.queryByText(/mlfa_secret/)).toBeNull();
  });

  it('asks before replacing a token and before removing a machine', async () => {
    listMock.mockResolvedValue([agent()]);
    revokeMock.mockResolvedValue(undefined);
    rotateMock.mockResolvedValue({ ...agent(), token: 'mlfa_new', command: 'docker run mlfa_new', command_windows: 'win mlfa_new', env_file: '' });
    const user = userEvent.setup();
    render(wrap(<ComputeAgents />));
    await user.click(await screen.findByRole('button', { name: /New token/ }));
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'New token' }));
    await waitFor(() => expect(rotateMock).toHaveBeenCalledWith('ws-1', 'a1'));
    expect(await screen.findByText('docker run mlfa_new')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /Remove/ }));
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Remove' }));
    await waitFor(() => expect(revokeMock).toHaveBeenCalledWith('ws-1', 'a1'));
  });
});

describe('<ComputeTargetPicker>', () => {
  it('offers the server and online agents; an offline one cannot be chosen', async () => {
    listMock.mockResolvedValue([agent(), agent({ id: 'a3', name: 'Sleeping', status: 'offline', has_gpu: false, gpus: [] })]);
    const onChange = vi.fn();
    const user = userEvent.setup();
    render(wrap(<ComputeTargetPicker wsId="ws-1" value="" onChange={onChange} />));
    const group = await screen.findByTestId('compute-target');
    expect(within(group).getByLabelText(/mymlflow server/i)).toBeChecked();
    expect(within(group).getByLabelText(/Sleeping/)).toBeDisabled();
    expect(within(group).getByText(/GPU models/)).toBeInTheDocument(); // a GPU agent is online
    await user.click(within(group).getByLabelText(/GPU box/));
    expect(onChange).toHaveBeenCalledWith('a1');
  });

  it('only points to the setup when the workspace has no machine', async () => {
    listMock.mockResolvedValue([]);
    render(wrap(<ComputeTargetPicker wsId="ws-1" value="" onChange={() => {}} />));
    expect(await screen.findByTestId('compute-none')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Add a machine' })).toHaveAttribute('href', '/workspaces/ws-1/settings/compute');
  });

  it('shows no GPU line when only CPU machines are online', async () => {
    listMock.mockResolvedValue([agent({ has_gpu: false, gpus: [] })]);
    render(wrap(<ComputeTargetPicker wsId="ws-1" value="a1" onChange={() => {}} />));
    const group = await screen.findByTestId('compute-target');
    expect(within(group).queryByText(/GPU models/)).toBeNull();
    expect(within(group).getByText(/the model stays there/i)).toBeInTheDocument();
  });
});
