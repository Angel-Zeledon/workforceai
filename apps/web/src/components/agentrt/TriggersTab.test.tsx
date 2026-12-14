import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { AgentTrigger } from '@/api/agentrt';
import { NOW, version } from './shipFixtures';

const ship = vi.hoisted(() => ({
  triggers: vi.fn(),
  createTrigger: vi.fn(),
  patchTrigger: vi.fn(),
  deleteTrigger: vi.fn(),
  fireTrigger: vi.fn(),
  rotateTriggerSecret: vi.fn(),
  triggerEvents: vi.fn(),
}));
const api = vi.hoisted(() => ({ run: vi.fn(), stepsAfter: vi.fn(), trace: vi.fn(), cancel: vi.fn() }));
vi.mock('@/api/agentrt', async (orig) => ({
  ...(await orig<typeof import('@/api/agentrt')>()),
  agentShipApi: ship,
  agentApi: api,
}));

import { TriggersTab } from './TriggersTab';
import { curlExample } from './shipHelpers';

const hook: AgentTrigger = {
  id: 't1',
  agent_id: 'a1',
  kind: 'webhook',
  config: {},
  input: null,
  version: null,
  enabled: true,
  min_interval_seconds: 60,
  secret_prefix: 'agt_supers',
  hook_path: '/api/v1/agent-hooks/t1',
  last_fired_at: null,
  last_status: null,
  last_error: null,
  last_run_id: null,
  created_by: 'u1',
  created_at: NOW,
};

function setup() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <TriggersTab wsId="w1" agentId="a1" canWrite versions={[version(2), version(1)]} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  ship.triggerEvents.mockResolvedValue(['agent.run_finished', 'run.failed']);
});

describe('TriggersTab', () => {
  it('shows a webhook secret once, with the address and a curl example', async () => {
    const secret = 'agt_supersecret_value_123';
    ship.triggers.mockResolvedValueOnce([]).mockResolvedValue([hook]);
    ship.createTrigger.mockResolvedValue({ ...hook, secret });
    const user = userEvent.setup();
    setup();
    await user.click(await screen.findByRole('button', { name: 'New trigger' }));
    await user.selectOptions(screen.getByLabelText('Kind'), 'webhook');
    await user.click(screen.getByRole('button', { name: 'Create trigger' }));
    await waitFor(() =>
      expect(ship.createTrigger).toHaveBeenCalledWith('w1', 'a1', expect.objectContaining({ kind: 'webhook', config: {} })),
    );
    expect(await screen.findByText(secret)).toBeInTheDocument();
    expect(screen.getByText(/X-Agent-Token: agt_supersecret_value_123/)).toBeInTheDocument();
    expect(await screen.findByText('Secret starts with agt_supers')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Done, I saved it' }));
    expect(screen.queryByText(secret)).not.toBeInTheDocument();
    expect(screen.queryByText(/X-Agent-Token: agt_supersecret/)).not.toBeInTheDocument();
  });

  it('creates an event trigger limited to this agent and fires a trigger now', async () => {
    ship.triggers.mockResolvedValue([{ ...hook, id: 't2', kind: 'schedule', config: { cron: '0 7 * * 1' }, hook_path: null }]);
    ship.createTrigger.mockResolvedValue({ ...hook, id: 't3', kind: 'event' });
    ship.fireTrigger.mockResolvedValue({ status: 'debounced' });
    const user = userEvent.setup();
    setup();
    expect(await screen.findByText('cron 0 7 * * 1')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Fire now' }));
    expect(await screen.findByText('Not started: too soon after the last run.')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'New trigger' }));
    await user.selectOptions(screen.getByLabelText('Kind'), 'event');
    await user.click(await screen.findByLabelText('agent.run_finished'));
    await user.click(screen.getByLabelText('Only events about this agent'));
    await user.click(screen.getByRole('button', { name: 'Create trigger' }));
    await waitFor(() =>
      expect(ship.createTrigger).toHaveBeenCalledWith(
        'w1',
        'a1',
        expect.objectContaining({ kind: 'event', config: { events: ['agent.run_finished'], agent_id: 'a1' } }),
      ),
    );
  });

  it('writes the curl example with the secret in a header', () => {
    expect(curlExample('https://x.test', '/api/v1/agent-hooks/t1', 's3cret')).toContain('-H "X-Agent-Token: s3cret"');
  });
});
