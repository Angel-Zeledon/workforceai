import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { agent, run, step, version } from './shipFixtures';
import { mergeSteps, nextCursor } from './shipHelpers';

const api = vi.hoisted(() => ({
  versions: vi.fn(),
  startWith: vi.fn(),
  run: vi.fn(),
  stepsAfter: vi.fn(),
  trace: vi.fn(),
  cancel: vi.fn(),
}));
vi.mock('@/api/agentrt', async (orig) => ({ ...(await orig<typeof import('@/api/agentrt')>()), agentApi: api }));

import { PlaygroundTab } from './PlaygroundTab';

function setup() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <PlaygroundTab wsId="w1" agent={agent} canWrite />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  api.versions.mockResolvedValue([version(2), version(1)]);
});

describe('step polling helpers', () => {
  it('re-reads from the first step that can still change', () => {
    const steps = [step({ seq: 1 }), step({ seq: 2, kind: 'tool', status: 'awaiting_approval' }), step({ seq: 3 })];
    expect(nextCursor(steps)).toBe(1);
    expect(nextCursor([step({ seq: 1 }), step({ seq: 2, kind: 'tool' })])).toBe(2);
    expect(nextCursor([])).toBe(0);
    const merged = mergeSteps(steps, [step({ seq: 2, kind: 'tool', status: 'ok' }), step({ seq: 4 })]);
    expect(merged.map((s) => `${s.seq}:${s.status}`)).toEqual(['1:ok', '2:ok', '3:ok', '4:ok']);
  });
});

describe('PlaygroundTab', () => {
  it('starts a run in a thread and polls its steps until it finishes', async () => {
    api.startWith.mockResolvedValue(run());
    api.run
      .mockResolvedValueOnce(run({ status: 'running' }))
      .mockResolvedValue(
        run({ status: 'succeeded', output: { answer: 'All good' }, steps: 3, tokens_in: 300, tokens_out: 60, cost_micro: 1500 }),
      );
    api.stepsAfter
      .mockResolvedValueOnce([step({ seq: 1, output: { action: 'tool', tool: 'list_runs', arguments: { limit: 5 }, thought: 'Check the runs first' } })])
      .mockResolvedValueOnce([
        step({ seq: 2, kind: 'tool', tool: 'list_runs', risk: 'read', input: { limit: 5 }, output: { total: 0 } }),
        step({ seq: 3, kind: 'tool', tool: 'comment_on_run', risk: 'write', status: 'denied', error_code: 'agent_eval_simulated', output: { simulated: true } }),
      ])
      .mockResolvedValue([]);

    const user = userEvent.setup();
    setup();
    await user.type(screen.getByLabelText('Task'), 'check');
    await user.type(screen.getByLabelText('Conversation key (optional)'), 't1');
    await user.click(screen.getByRole('button', { name: 'Run' }));
    await waitFor(() => expect(api.startWith).toHaveBeenCalledWith('w1', 'a1', { input: 'check', version: undefined, thread: 't1' }));

    expect(await screen.findByText('Check the runs first')).toBeInTheDocument();
    expect(screen.getByText('Model decision')).toBeInTheDocument();
    expect(api.stepsAfter).toHaveBeenCalledWith('w1', 'r9', 0);

    expect(await screen.findByText('Simulated', {}, { timeout: 4000 })).toBeInTheDocument();
    expect(api.stepsAfter).toHaveBeenCalledWith('w1', 'r9', 1);
    expect(screen.getAllByText('Tool call')).toHaveLength(2);
    expect(screen.getByText('Evaluation run: this action was recorded but not executed.')).toBeInTheDocument();
    expect(await screen.findByText('All good', {}, { timeout: 4000 })).toBeInTheDocument();
    expect(screen.getByText('Succeeded')).toBeInTheDocument();
    expect(screen.getByText('US$ 0.0015')).toBeInTheDocument();
  });

  it('refuses a JSON task that does not parse', async () => {
    const user = userEvent.setup();
    setup();
    await user.click(screen.getByLabelText('JSON'));
    await user.type(screen.getByLabelText('Task'), 'not json');
    await user.click(screen.getByRole('button', { name: 'Run' }));
    expect(await screen.findByText('This is not valid JSON.')).toBeInTheDocument();
    expect(api.startWith).not.toHaveBeenCalled();
  });
});
