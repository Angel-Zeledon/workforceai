import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { Agent, AgentApproval, AgentRun, AgentStep } from '@/api/agentrt';
import { AgentsPanel } from './AgentsPanel';

const api = vi.hoisted(() => ({
  catalog: vi.fn(),
  agents: vi.fn(),
  agent: vi.fn(),
  create: vi.fn(),
  start: vi.fn(),
  runs: vi.fn(),
  run: vi.fn(),
  steps: vi.fn(),
  cancel: vi.fn(),
  approvals: vi.fn(),
  decide: vi.fn(),
}));

vi.mock('@/api/agentrt', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/agentrt')>();
  return { ...actual, agentApi: api };
});

const NOW = '2026-12-13T10:00:00Z';

const agent: Agent = {
  id: 'a1',
  workspace_id: 'w1',
  name: 'reviewer',
  description: 'Reviews runs',
  status: 'active',
  latest_version: 2,
  created_by: 'u1',
  created_at: NOW,
  updated_at: NOW,
  spec: {
    instructions: 'Review',
    tools: ['comment_on_run', 'list_runs'],
    limits: { max_steps: 8, max_tool_calls: 10, max_write_calls: 3, timeout_s: 300, max_tokens: 60000 },
  },
  runs_total: 1,
};

const run: AgentRun = {
  id: 'r1',
  workspace_id: 'w1',
  agent_id: 'a1',
  agent_name: 'reviewer',
  version: 2,
  status: 'failed',
  input: 'go',
  output: null,
  error_code: 'agent_limit_steps',
  error_params: null,
  initiated_by: 'u1',
  trigger: { kind: 'manual' },
  trace_id: 't'.repeat(32),
  steps: 8,
  tool_calls: 1,
  write_calls: 0,
  tokens_in: 10,
  tokens_out: 5,
  cost_micro: 0,
  cancel_requested: false,
  started_at: NOW,
  finished_at: NOW,
  created_at: NOW,
};

const step: AgentStep = {
  id: 's1',
  seq: 2,
  kind: 'tool',
  status: 'ok',
  tool: 'list_runs',
  risk: 'read',
  input: { limit: 5 },
  output: { total: 0, runs: [] },
  error_code: null,
  span_id: 'abcdabcdabcdabcd',
  started_at: NOW,
  ended_at: NOW,
  latency_ms: 12,
  tokens_in: 0,
  tokens_out: 0,
};

const approval: AgentApproval = {
  id: 'ap1',
  run_id: 'r2',
  agent_id: 'a1',
  agent_name: 'reviewer',
  tool: 'comment_on_run',
  risk: 'write',
  arguments: { run_id: 'x', body: 'Looks good' },
  summary: 'post a review',
  state: 'pending',
  requested_by: 'u2',
  decided_by: null,
  decided_at: null,
  decision_reason: null,
  created_at: NOW,
  can_decide: true,
};

function wrap(ui: ReactNode, entry = '/workspaces/w1/models?tab=agents') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[entry]}>{ui}</MemoryRouter>
    </QueryClientProvider>
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  api.agents.mockResolvedValue([agent]);
  api.agent.mockResolvedValue(agent);
  api.approvals.mockResolvedValue([]);
  api.runs.mockResolvedValue([run]);
  api.run.mockResolvedValue(run);
  api.steps.mockResolvedValue([step]);
  api.catalog.mockResolvedValue({
    tools: [
      { name: 'list_runs', description: 'Recent runs', risk: 'read', input_schema: {}, output_schema: {}, replay_safe: true },
      { name: 'comment_on_run', description: 'Comment', risk: 'write', input_schema: {}, output_schema: {}, replay_safe: false },
    ],
    deployment_tool_prefix: 'deployment:',
    defaults: { limits: agent.spec!.limits, approval: { write: 'approve', destructive: 'approve' } },
  });
});

describe('AgentsPanel', () => {
  it('lists agents and shows an empty approval inbox', async () => {
    render(wrap(<AgentsPanel wsId="w1" canWrite />));
    expect(await screen.findByText('reviewer')).toBeInTheDocument();
    expect(screen.getByText('1 run')).toBeInTheDocument();
    expect(await screen.findByText('Nothing waiting for approval.')).toBeInTheDocument();
  });

  it('approves a pending call with a reason', async () => {
    api.approvals.mockResolvedValue([approval]);
    api.decide.mockResolvedValue({ ...approval, state: 'approved' });
    const user = userEvent.setup();
    render(wrap(<AgentsPanel wsId="w1" canWrite />));
    expect(await screen.findByText('comment_on_run')).toBeInTheDocument();
    expect(screen.getByText(/Looks good/)).toBeInTheDocument();
    await user.type(screen.getByLabelText('Reason (optional)'), 'ok');
    await user.click(screen.getByRole('button', { name: 'Approve' }));
    await waitFor(() => expect(api.decide).toHaveBeenCalledWith('w1', 'ap1', true, 'ok'));
  });

  it('hides decision buttons when the caller may not decide', async () => {
    api.approvals.mockResolvedValue([{ ...approval, can_decide: false }]);
    render(wrap(<AgentsPanel wsId="w1" canWrite />));
    expect(await screen.findByText('Another approver must decide.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument();
  });

  it('creates an agent with the chosen tools and write mode', async () => {
    api.create.mockResolvedValue(agent);
    const user = userEvent.setup();
    render(wrap(<AgentsPanel wsId="w1" canWrite />));
    await user.click(await screen.findByRole('button', { name: 'New agent' }));
    await user.type(screen.getByLabelText('Name'), 'helper');
    await user.type(screen.getByLabelText('Instructions'), 'Do things');
    await user.click(await screen.findByLabelText(/list_runs/));
    await user.selectOptions(screen.getByLabelText('Changes by the agent'), 'auto');
    await user.click(screen.getByRole('button', { name: 'Create agent' }));
    await waitFor(() =>
      expect(api.create).toHaveBeenCalledWith('w1', {
        name: 'helper',
        description: undefined,
        spec: { instructions: 'Do things', tools: ['list_runs'], limits: { max_steps: 8 }, approval: { write: 'auto' } },
      }),
    );
  });

  it('opens a run with its stop reason and steps', async () => {
    render(wrap(<AgentsPanel wsId="w1" canWrite />, '/workspaces/w1/models?tab=agents&agent=a1&run=r1'));
    expect(await screen.findByText(/maximum number of steps/)).toBeInTheDocument();
    expect(await screen.findByText('Tool call')).toBeInTheDocument();
    expect(screen.getByText('12 ms')).toBeInTheDocument();
  });

  it('viewers cannot create or run', async () => {
    render(wrap(<AgentsPanel wsId="w1" canWrite={false} />, '/workspaces/w1/models?tab=agents&agent=a1'));
    expect(await screen.findByText('Version 2')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Run' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'New agent' })).not.toBeInTheDocument();
  });
});
