import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { BillingOverview } from '@/api/types';

const getMock = vi.hoisted(() => vi.fn());
vi.mock('@/api/endpoints', () => ({
  billingApi: { get: (ws: string) => getMock(ws) },
  workspacesApi: {
    get: () => Promise.resolve({ id: 'ws-1', name: 'Demo', description: null, created_at: '', created_by: 'u' }),
  },
}));

import { UsagePlan } from './UsagePlan';

const overview: BillingOverview = {
  workspace_id: 'ws-1',
  plan: 'evaluation',
  plan_label: 'Evaluation',
  evaluation: true,
  limits: {
    max_dataset_bytes: 1024,
    max_datasets: 10,
    max_concurrent_trials: 5,
    max_storage_bytes: 1024,
    max_members: 5,
    gpu: false,
    max_agents: 5,
    max_agent_runs_per_day: 100,
    max_agent_triggers: 10,
    max_agent_publications: 3,
    max_agent_memory_items: 500,
    max_agent_eval_cases: 50,
  },
  usage: [
    { key: 'ai_agents', label: 'AI agents', current: 2, max: 5, unit: 'count' },
    { key: 'agent_runs_today', label: 'AI agent runs today', current: 40, max: 100, unit: 'count', period: 'day' },
    { key: 'agent_triggers', label: 'AI agent triggers', current: 1, max: 10, unit: 'count' },
    { key: 'agent_publications', label: 'Published AI agents', current: 3, max: 3, unit: 'count' },
    { key: 'agent_memory_items', label: 'AI agent memory items', current: 12, max: 500, unit: 'count' },
  ],
  artifact_bytes: 0,
  dataset_bytes: 0,
};

describe('Usage page: AI agent meters', () => {
  it('labels the five agent counters and explains each one', async () => {
    getMock.mockResolvedValue(overview);
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={['/workspaces/ws-1/billing']}>
          <Routes>
            <Route path="/workspaces/:wsId/billing" element={<UsagePlan />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    for (const label of ['AI agents', 'AI agent runs today', 'AI agent triggers', 'Published AI agents', 'AI agent memory items']) {
      expect(await screen.findByText(label)).toBeInTheDocument();
      expect(screen.getByRole('button', { name: `About ${label}` })).toBeInTheDocument();
    }
    expect(screen.getByRole('meter', { name: /Published AI agents/ })).toHaveAttribute('aria-valuenow', '3');
  });
});
