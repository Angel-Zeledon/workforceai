import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { EvalCandidate } from '@/api/llmEval';
import { LlmEvalPanel } from './LlmEvalPanel';
import { EndpointQuality } from './EndpointQuality';
import { buildChecks } from './RunDialog';
import { bestCandidate } from './format';

const cand = (id: string, pass: number | null, cost = 0.01): EvalCandidate => ({
  id,
  position: 0,
  label: id,
  endpoint: 'ep',
  model: 'm',
  system_prompt: null,
  status: 'succeeded',
  rows_done: 3,
  error_code: null,
  summary: {
    rows: 3, answered: 3, errors: 0, not_run: 0, checked: 3, passed: 2, pass_rate: pass, judge: null,
    latency_ms: { mean: 10, p50: 9, p95: 20 }, tokens_in: 1, tokens_out: 1, cost_usd: cost,
    cost_per_row_usd: 0.001, stopped_by_budget: false, run_cap_hit: false,
  },
});

const settings = {
  json_schema: null, sample_rate: 0, sample_retention_days: 7, error_pct: null, p95_ms: null,
  refusal_pct: null, empty_pct: null, schema_fail_pct: null, min_calls: 20,
  max_sample_rate: 0.2, max_retention_days: 30, max_samples: 500,
};

vi.mock('@/api/llmEval', () => ({
  evalApi: {
    limits: () => Promise.resolve({ max_rows: 200, max_candidates: 4, default_budget_usd: 2, max_budget_usd: 20, check_types: [] }),
    sets: () => Promise.resolve([{ id: 's1', workspace_id: 'w1', name: 'support-qa', description: null, row_count: 3, created_at: '2026-12-01T00:00:00Z', updated_at: '2026-12-01T00:00:00Z' }]),
    rows: () => Promise.resolve([{ id: 'r1', position: 0, input: 'What is 2+2?', expected: '4' }]),
    runs: () => Promise.resolve([]),
    monitor: () =>
      Promise.resolve({
        days: 14,
        daily: [{ day: '2026-12-06', calls: 4, errors: 1, input_tokens: 1, output_tokens: 1, cost_usd: 0, p50_latency_ms: 100, p95_latency_ms: 300, empty_rate: 0, refusal_rate: 25, schema_fail_rate: null }],
        totals: { calls: 4, errors: 1, error_rate: 25, cost_usd: 0, empty_rate: 0, refusal_rate: 25, schema_fail_rate: null, inspected_calls: 4, p50_latency_ms: 100, p95_latency_ms: 300 },
        settings,
      }),
    alerts: () => Promise.resolve([{ id: 'a1', endpoint_id: 'e1', endpoint: 'bot', day: '2026-12-06', kind: 'error_rate', value: 25, threshold: 10, calls: 40, status: 'open', created_at: '2026-12-06T10:00:00Z' }]),
    samples: () => Promise.resolve([]),
  },
}));
vi.mock('@/api/llmEndpoints', () => ({ llmApi: { endpoints: () => Promise.resolve([]) } }));
vi.mock('@/components/PlotlyFigure', () => ({ PlotlyFigure: ({ ariaLabel }: { ariaLabel: string }) => <div role="img" aria-label={ariaLabel} /> }));

function wrap(ui: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={qc}>
      <MemoryRouter>{ui}</MemoryRouter>
    </QueryClientProvider>
  );
}

describe('helpers', () => {
  it('builds checks from the form and reports what is missing', () => {
    const form = { pattern: '', contains: '', schema: '{"type": "object"}', absTol: '0.5', relTol: '0' };
    expect(buildChecks(new Set(['exact', 'numeric']), form).checks).toEqual([
      { type: 'exact' },
      { type: 'numeric', abs_tol: 0.5, rel_tol: 0 },
    ]);
    expect(buildChecks(new Set(['regex']), form).error).toBe('pattern');
    expect(buildChecks(new Set(['json_schema']), { ...form, schema: '{oops' }).error).toBe('schema');
    expect(buildChecks(new Set(['contains']), { ...form, contains: 'x' }).checks).toEqual([{ type: 'contains', value: 'x' }]);
  });

  it('picks the best candidate only when there is something to compare', () => {
    expect(bestCandidate([cand('a', 0.5)])).toBeNull();
    expect(bestCandidate([cand('a', 0.5), cand('b', 0.9)])?.id).toBe('b');
    expect(bestCandidate([cand('a', 0.9, 0.5), cand('b', 0.9, 0.01)])?.id).toBe('b');
  });
});

describe('<LlmEvalPanel>', () => {
  beforeEach(() => vi.clearAllMocks());

  it('lists test sets and opens one with its rows; viewers cannot write', async () => {
    render(wrap(<LlmEvalPanel wsId="w1" canWrite={false} />));
    const set = await screen.findByText('support-qa');
    expect(screen.queryByRole('button', { name: /create test set/i })).not.toBeInTheDocument();
    await userEvent.click(set);
    expect(await screen.findByText('What is 2+2?')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /run against endpoints/i })).not.toBeInTheDocument();
  });

  it('shows the create and run buttons to a writer', async () => {
    render(wrap(<LlmEvalPanel wsId="w1" canWrite />));
    await userEvent.click(await screen.findByText('support-qa'));
    expect(await screen.findByRole('button', { name: /run against endpoints/i })).toBeEnabled();
    expect(screen.getByRole('button', { name: /create test set/i })).toBeDisabled();
  });
});

describe('<EndpointQuality>', () => {
  it('shows the rates, the alert and keeps sampling off for a non-admin', async () => {
    render(wrap(<EndpointQuality wsId="w1" endpointId="e1" isAdmin={false} canWrite />));
    expect(await screen.findByText('Refusals')).toBeInTheDocument();
    expect(await screen.findByText(/Error rate \(%\)/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /mark as seen/i })).toBeInTheDocument();
    expect(screen.getByText(/only workspace admins can change these settings/i)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /save settings/i })).not.toBeInTheDocument();
    expect(screen.queryByText('Kept examples')).not.toBeInTheDocument();
  });

  it('lets an admin save settings; sampling starts off', async () => {
    render(wrap(<EndpointQuality wsId="w1" endpointId="e1" isAdmin canWrite />));
    expect(await screen.findByRole('button', { name: /save settings/i })).toBeEnabled();
    expect(screen.getByRole('checkbox', { name: /keep a redacted sample/i })).not.toBeChecked();
  });
});
