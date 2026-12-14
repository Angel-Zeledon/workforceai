import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { EvalRun, EvalSet } from '@/api/agentrt';
import { formatDateTime } from '@/i18n/format';
import { catalog, NOW, version } from './shipFixtures';
import { caseToDraft, draftToCase } from './evalDraft';

const ship = vi.hoisted(() => ({
  evalSets: vi.fn(),
  evalRuns: vi.fn(),
  evalRun: vi.fn(),
  createEvalSet: vi.fn(),
  patchEvalSet: vi.fn(),
  deleteEvalSet: vi.fn(),
  startEval: vi.fn(),
}));
vi.mock('@/api/agentrt', async (orig) => ({ ...(await orig<typeof import('@/api/agentrt')>()), agentShipApi: ship }));

import { EvalsTab } from './EvalsTab';

const set: EvalSet = {
  id: 'es1',
  agent_id: 'a1',
  name: 'smoke',
  description: null,
  cases: [{ input: 'How many runs failed?', expected: '0', required_tools: ['list_runs'] }],
  pass_threshold: 0.8,
  judge_endpoint: null,
  created_by: 'u1',
  created_at: NOW,
  updated_at: NOW,
};

const evalRun: EvalRun = {
  id: 'er1',
  agent_id: 'a1',
  eval_set_id: 'es1',
  version: 2,
  status: 'failed',
  threshold: 0.8,
  score: 0.5,
  passed_cases: 0,
  total_cases: 1,
  results: [
    {
      index: 0,
      run_id: 'r1',
      status: 'succeeded',
      score: 0.5,
      passed: false,
      steps: 3,
      checks: [
        { type: 'contains', passed: true, detail: null },
        { type: 'required_tool', tool: 'list_runs', passed: true },
        { type: 'forbidden_tool', tool: 'rollback_*', passed: false, detail: 'rollback_deployment' },
        { type: 'max_steps', passed: false, detail: '3 steps' },
      ],
    },
  ],
  cost_usd: 0.012,
  error_code: null,
  created_by: 'u1',
  created_at: NOW,
  finished_at: NOW,
};

function setup() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <EvalsTab wsId="w1" agentId="a1" versions={[version(2), version(1)]} latest={2} catalog={catalog} canWrite />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  ship.evalSets.mockResolvedValue([set]);
  ship.evalRuns.mockResolvedValue([evalRun]);
  ship.evalRun.mockResolvedValue(evalRun);
});

describe('EvalsTab', () => {
  it('lists evaluations and opens one with its per-task checks', async () => {
    const user = userEvent.setup();
    setup();
    expect((await screen.findAllByText('smoke')).length).toBeGreaterThan(0);
    await user.click(await screen.findByRole('button', { name: formatDateTime(NOW) }));
    expect(await screen.findByText('Task 1')).toBeInTheDocument();
    expect(screen.getByText('Required tool')).toBeInTheDocument();
    expect(screen.getByText('Forbidden tool')).toBeInTheDocument();
    expect(screen.getByText('rollback_deployment')).toBeInTheDocument();
    expect(screen.getByText('Step limit')).toBeInTheDocument();
    expect(screen.getByText(/Score 0.500 \(pass at 0.80\) · 0 of 1 tasks passed/)).toBeInTheDocument();
  });

  it('evaluates the chosen version', async () => {
    ship.startEval.mockResolvedValue({ ...evalRun, id: 'er2', status: 'running' });
    const user = userEvent.setup();
    setup();
    await user.selectOptions(await screen.findByLabelText('Version to evaluate'), '1');
    await user.click(screen.getByRole('button', { name: 'Evaluate version 1' }));
    await waitFor(() => expect(ship.startEval).toHaveBeenCalledWith('w1', 'es1', 1));
  });

  it('creates a task set from imported JSON', async () => {
    ship.createEvalSet.mockResolvedValue(set);
    const user = userEvent.setup();
    setup();
    await user.click(await screen.findByRole('button', { name: 'New task set' }));
    await user.type(screen.getByLabelText('Name'), 'regression');
    fireEvent.change(screen.getByLabelText('Tasks (JSON list)'), {
      target: { value: JSON.stringify([{ input: { order: 7 }, expected: 'shipped', forbidden_tools: ['rollback_*'] }]) },
    });
    await user.click(screen.getByRole('button', { name: 'Import' }));
    await user.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(ship.createEvalSet).toHaveBeenCalledWith('w1', 'a1', {
        name: 'regression',
        description: null,
        cases: [{ input: { order: 7 }, expected: 'shipped', forbidden_tools: ['rollback_*'] }],
        pass_threshold: 0.8,
        judge_endpoint: null,
      }),
    );
  });

  it('turns task drafts back into cases', () => {
    const c = { input: 'hi', checks: [{ type: 'regex' as const, pattern: 'h.' }], max_steps: 4, required_tools: ['a', 'b'] };
    expect(draftToCase(caseToDraft(c))).toEqual(c);
    expect(draftToCase({ ...caseToDraft(c), inputJson: true, inputText: '{bad' })).toBeInstanceOf(Error);
  });
});
