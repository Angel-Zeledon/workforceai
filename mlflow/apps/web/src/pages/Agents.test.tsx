import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { agent, catalog, version } from '@/components/agentrt/shipFixtures';

const api = vi.hoisted(() => ({
  catalog: vi.fn(),
  agents: vi.fn(),
  agentsAll: vi.fn(),
  agent: vi.fn(),
  create: vi.fn(),
  patch: vi.fn(),
  versions: vi.fn(),
  createVersion: vi.fn(),
}));

vi.mock('@/api/agentrt', async (orig) => ({ ...(await orig<typeof import('@/api/agentrt')>()), agentApi: api }));
vi.mock('@/hooks/useWorkspaceAccess', () => ({
  useWorkspaceAccess: () => ({ role: 'owner', isLoading: false, canWrite: true, isAdmin: true }),
}));
vi.mock('@/api/genai', () => ({ genaiApi: { prompts: vi.fn(), prompt: vi.fn(), version: vi.fn() } }));

import { Agents } from './Agents';

function setup(url = '/workspaces/w1/agents') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[url]}>
        <Routes>
          <Route path="/workspaces/:wsId/agents" element={<Agents />} />
          <Route path="/workspaces/:wsId/agents/:agentId" element={<Agents />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  api.agents.mockResolvedValue([agent]);
  api.agentsAll.mockResolvedValue([agent, { ...agent, id: 'a3', name: 'old', status: 'archived' }]);
  api.agent.mockResolvedValue(agent);
  api.catalog.mockResolvedValue(catalog);
  api.versions.mockResolvedValue([version(2), version(1)]);
});

describe('Agents page', () => {
  it('lists agents with status, version, runs, spend and budget', async () => {
    setup();
    const link = await screen.findByRole('link', { name: 'reviewer' });
    expect(link).toHaveAttribute('href', '/workspaces/w1/agents/a1');
    expect(screen.getByText('Version 2')).toBeInTheDocument();
    expect(screen.getByText('Active')).toBeInTheDocument();
    expect(screen.getByText('US$ 1.50')).toBeInTheDocument();
    expect(screen.getByText('US$ 10.00')).toBeInTheDocument();
  });

  it('shows archived agents on request and archives one', async () => {
    api.patch.mockResolvedValue({ ...agent, status: 'archived' });
    const user = userEvent.setup();
    setup();
    await screen.findByRole('link', { name: 'reviewer' });
    await user.click(screen.getByRole('button', { name: 'Archive' }));
    await waitFor(() => expect(api.patch).toHaveBeenCalledWith('w1', 'a1', { status: 'archived' }));
    await user.click(screen.getByLabelText('Show archived agents'));
    expect(await screen.findByRole('link', { name: 'old' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Restore' })).toBeInTheDocument();
  });

  it('creates an agent with a minimal spec and opens it', async () => {
    api.create.mockResolvedValue({ ...agent, id: 'a2', name: 'helper' });
    api.agent.mockResolvedValue({ ...agent, id: 'a2', name: 'helper' });
    const user = userEvent.setup();
    setup();
    await user.click(await screen.findByRole('button', { name: 'New agent' }));
    await user.type(screen.getByLabelText('Name'), 'helper');
    await user.type(screen.getByLabelText('Instructions'), 'Do things');
    await user.click(screen.getByRole('button', { name: 'Create agent' }));
    await waitFor(() =>
      expect(api.create).toHaveBeenCalledWith('w1', {
        name: 'helper',
        description: undefined,
        spec: { instructions: 'Do things', tools: [] },
      }),
    );
    await waitFor(() => expect(api.agent).toHaveBeenCalledWith('w1', 'a2'));
    expect(await screen.findByRole('heading', { name: 'helper' })).toBeInTheDocument();
  });

  it('opens an agent on the tab in the URL', async () => {
    setup('/workspaces/w1/agents/a1?tab=versions');
    expect(await screen.findByRole('heading', { name: 'reviewer' })).toBeInTheDocument();
    expect(await screen.findByText('note 1')).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: 'Versions' })).toHaveAttribute('aria-selected', 'true');
  });
});
