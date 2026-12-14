import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { AgentPublication } from '@/api/agentrt';
import { apiError, NOW, version } from './shipFixtures';

const ship = vi.hoisted(() => ({
  publications: vi.fn(),
  evalSets: vi.fn(),
  createPublication: vi.fn(),
  patchPublication: vi.fn(),
  deletePublication: vi.fn(),
  gate: vi.fn(),
  newEmbedToken: vi.fn(),
}));
vi.mock('@/api/agentrt', async (orig) => ({ ...(await orig<typeof import('@/api/agentrt')>()), agentShipApi: ship }));

import { PublishTab } from './PublishTab';
import { pythonSnippet } from './shipHelpers';

const pub: AgentPublication = {
  id: 'p1',
  agent_id: 'a1',
  agent_name: 'reviewer',
  alias: 'helpdesk',
  version: 1,
  enabled: true,
  chat_page: false,
  mcp: false,
  allowed_origins: [],
  public_daily_cap: null,
  embed_prefix: null,
  has_embed_token: false,
  gate_eval_set_id: 'es1',
  gate_min_score: 0.8,
  last_gate: null,
  openai_base_url: '/llm/v1/agents/helpdesk',
  openai_model: 'agent:helpdesk',
  created_by: 'u1',
  created_at: NOW,
  updated_at: NOW,
};

function setup() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <PublishTab wsId="w1" agentId="a1" latest={2} versions={[version(2), version(1)]} canWrite />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  ship.publications.mockResolvedValue([pub]);
  ship.evalSets.mockResolvedValue([]);
});

describe('PublishTab', () => {
  it('shows the OpenAI base URL and a Python example for the alias', async () => {
    setup();
    const base = `${window.location.origin}/llm/v1/agents/helpdesk`;
    expect(await screen.findByText(base)).toBeInTheDocument();
    expect(screen.getByText(/model="agent:helpdesk"/)).toBeInTheDocument();
    expect(pythonSnippet(base, 'helpdesk', 'w1')).toContain('X-Workspace-Id');
  });

  it('shows the chat-page token once after publishing', async () => {
    const token = 'age_00000000-0000-0000-0000-000000000000.abcdefghijklmnopqrst';
    ship.createPublication.mockResolvedValue({ ...pub, id: 'p2', alias: 'support', chat_page: true, has_embed_token: true, embed_token: token });
    const user = userEvent.setup();
    setup();
    await user.click(await screen.findByRole('button', { name: 'Publish a version' }));
    await user.type(screen.getByLabelText('Alias'), 'Support');
    await user.click(screen.getByLabelText('Hosted chat page'));
    await user.click(screen.getByRole('button', { name: 'Publish' }));
    await waitFor(() =>
      expect(ship.createPublication).toHaveBeenCalledWith(
        'w1',
        'a1',
        expect.objectContaining({ alias: 'support', version: 2, chat_page: true }),
      ),
    );
    expect(await screen.findByText(token)).toBeInTheDocument();
    expect(screen.getByText(/only time it is shown/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: `${window.location.origin}/a/${token}` })).toBeInTheDocument();
    expect(screen.getByText(/<iframe src=/)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Done, I saved it' }));
    expect(screen.queryByText(token)).not.toBeInTheDocument();
  });

  it('explains a failed regression gate when moving the version', async () => {
    ship.patchPublication.mockRejectedValue(
      apiError(409, 'agent_gate_failed', { reason: 'below_threshold', score: 0.5, threshold: 0.8, previous_score: 0.9 }),
    );
    const user = userEvent.setup();
    setup();
    await user.selectOptions(await screen.findByLabelText('Move to version'), '2');
    await user.click(screen.getByRole('button', { name: 'Move' }));
    await waitFor(() => expect(ship.patchPublication).toHaveBeenCalledWith('w1', 'p1', { version: 2 }));
    expect(await screen.findByText('The new version did not pass the regression gate.')).toBeInTheDocument();
    expect(screen.getByText('Its score is below the threshold.')).toBeInTheDocument();
    expect(screen.getByText('Score 0.500 · threshold 0.800 · current version 0.900')).toBeInTheDocument();
  });

  it('previews the gate before moving', async () => {
    ship.gate.mockResolvedValue({ version: 2, passed: false, reason: 'not_evaluated', threshold: 0.8 });
    const user = userEvent.setup();
    setup();
    await user.selectOptions(await screen.findByLabelText('Move to version'), '2');
    await user.click(screen.getByRole('button', { name: 'Check the gate' }));
    await waitFor(() => expect(ship.gate).toHaveBeenCalledWith('w1', 'p1', 2));
    expect(await screen.findByText(/has not been evaluated/)).toBeInTheDocument();
  });
});
