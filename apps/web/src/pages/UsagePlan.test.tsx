import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { UsagePlan } from './UsagePlan';
import { formatBytes, formatHours } from './usagePlan.helpers';
import type { BillingOverview, PlanLimits } from '@/api/types';

const getMock = vi.fn();

vi.mock('@/api/endpoints', () => ({
  billingApi: { get: (ws: string) => getMock(ws) },
  workspacesApi: {
    get: () =>
      Promise.resolve({ id: 'ws-1', name: 'Demo', description: null, created_at: '', created_by: 'u' }),
  },
}));

function wrap(path = '/workspaces/ws-1/billing') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/workspaces/:wsId/billing" element={<UsagePlan />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  );
}

const EVAL_LIMITS: PlanLimits = {
  max_dataset_bytes: 25 * 1024 * 1024,
  max_datasets: 10,
  max_concurrent_trials: 25,
  max_storage_bytes: 1024 ** 3,
  max_members: 5,
  gpu: false,
};

const SELF_HOSTED: BillingOverview = {
  workspace_id: 'ws-1',
  plan: 'self_hosted',
  plan_label: 'Self-hosted',
  limits: null,
  usage: [
    { key: 'datasets', label: 'Datasets', current: 4, max: null, unit: 'count' },
    { key: 'storage', label: 'Storage', current: 2048, max: null, unit: 'bytes' },
    { key: 'concurrent_trials', label: 'Concurrent trials', current: 0, max: null, unit: 'count' },
    { key: 'members', label: 'Members', current: 2, max: null, unit: 'count' },
  ],
  artifact_bytes: 1024,
  dataset_bytes: 1024,
};

function evaluation(overrides: Partial<BillingOverview> = {}): BillingOverview {
  return {
    ...SELF_HOSTED,
    plan: 'evaluation',
    plan_label: 'Evaluation',
    evaluation: true,
    sales_email: 'sales@mlflow.es',
    license_url: 'https://mymlflow.com/license',
    limits: EVAL_LIMITS,
    usage: [
      { key: 'datasets', label: 'Datasets', current: 9, max: 10, unit: 'count' },
      { key: 'storage', label: 'Storage', current: 2048, max: 1024 ** 3, unit: 'bytes' },
      { key: 'concurrent_trials', label: 'Concurrent trials', current: 0, max: 25, unit: 'count' },
      { key: 'members', label: 'Members', current: 3, max: 5, unit: 'count' },
      { key: 'deployments', label: 'Deployments', current: 5, max: 5, unit: 'count' },
      { key: 'training_minutes', label: 'Training minutes', current: 12, max: 300, unit: 'minutes', period: 'month' },
      { key: 'endpoint_predictions', label: 'Endpoint predictions', current: 100, max: 20000, unit: 'count', period: 'month' },
    ],
    ...overrides,
  };
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe('<UsagePlan>', () => {
  it('self-hosted: says there are no limits and offers no license card', async () => {
    getMock.mockResolvedValue(SELF_HOSTED);
    render(wrap());
    expect(await screen.findByText('Self-hosted — no limits')).toBeInTheDocument();
    expect(screen.getByText('4')).toBeInTheDocument();
    expect(screen.queryByRole('meter')).not.toBeInTheDocument();
    expect(screen.queryByText('Buy a license')).not.toBeInTheDocument();
  });

  it('evaluation: one account type, every limit with real usage, CPU only', async () => {
    getMock.mockResolvedValue(evaluation());
    render(wrap());
    expect(await screen.findByText('Evaluation account')).toBeInTheDocument();
    expect(screen.getAllByRole('meter')).toHaveLength(7);
    const datasets = screen.getByRole('meter', { name: 'Datasets usage' });
    expect(datasets).toHaveAttribute('aria-valuenow', '9');
    expect(datasets).toHaveAttribute('aria-valuemax', '10');
    expect(screen.getByRole('meter', { name: 'Deployments usage' })).toHaveAttribute(
      'aria-valuetext',
      '5 of 5, at limit',
    );
    expect(screen.getByRole('meter', { name: 'Training minutes this month usage' })).toHaveAttribute(
      'aria-valuetext',
      '12 min of 300 min',
    );
    expect(screen.getByText('CPU only (no GPU)')).toBeInTheDocument();
    expect(screen.queryByText(/GPU training/i)).not.toBeInTheDocument();
  });

  it('evaluation: shows the reproductions-per-day and cost-budget caps like the other caps', async () => {
    const base = evaluation();
    getMock.mockResolvedValue({
      ...base,
      usage: [
        ...base.usage,
        { key: 'reproductions', label: 'Reproductions today', current: 10, max: 10, unit: 'count', period: 'day' },
        { key: 'cost_budgets', label: 'Cost budgets', current: 2, max: 5, unit: 'count' },
      ],
    });
    render(wrap());
    const repro = await screen.findByRole('meter', { name: 'Reproductions today usage' });
    expect(repro).toHaveAttribute('aria-valuetext', '10 of 10, at limit');
    expect(screen.getByRole('meter', { name: 'Cost budgets usage' })).toHaveAttribute('aria-valuenow', '2');
    // Every per-day cap (the evaluation's own and this one) says when it counts again.
    expect(screen.getAllByText('Counts again every day at 00:00 UTC.').length).toBeGreaterThan(0);
    expect(screen.getAllByRole('meter')).toHaveLength(9);
  });

  it('evaluation: shows the dashboard template and export caps as numbers', async () => {
    const base = evaluation();
    getMock.mockResolvedValue({
      ...base,
      usage: [
        ...base.usage,
        { key: 'dashboard_templates', label: 'Dashboard templates', current: 3, max: 10, unit: 'count' },
        { key: 'dashboard_exports', label: 'Dashboard exports today', current: 50, max: 50, unit: 'count', period: 'day' },
      ],
    });
    render(wrap());
    const tpl = await screen.findByRole('meter', { name: 'Dashboard templates usage' });
    expect(tpl).toHaveAttribute('aria-valuenow', '3');
    expect(tpl).toHaveAttribute('aria-valuemax', '10');
    const exp = screen.getByRole('meter', { name: 'Dashboard exports today usage' });
    expect(exp).toHaveAttribute('aria-valuetext', '50 of 50, at limit');
    expect(screen.queryByText(/upgrade|contact sales/i)).not.toBeInTheDocument();
  });

  it('evaluation: no plan picker, checkout or upgrade; a license call to action instead', async () => {
    getMock.mockResolvedValue(evaluation());
    render(wrap());
    const card = await screen.findByRole('region', { name: 'Need more, or your own server?' });
    expect(within(card).getByRole('link', { name: 'Buy a license' })).toHaveAttribute(
      'href',
      'mailto:sales@mlflow.es',
    );
    expect(within(card).getByRole('link', { name: 'About the license' })).toHaveAttribute(
      'href',
      'https://mymlflow.com/license',
    );
    expect(screen.queryByRole('button', { name: /upgrade|pay|checkout|manage billing/i })).not.toBeInTheDocument();
    expect(screen.queryByText('Plans')).not.toBeInTheDocument();
    expect(screen.queryByText(/Pro|Team plan/)).not.toBeInTheDocument();
  });

  it('evaluation: training jobs running and GPU hours this month, hours with one decimal', async () => {
    getMock.mockResolvedValue(
      evaluation({
        usage: [
          { key: 'training_jobs', label: 'Training jobs', current: 1, max: 2, unit: 'count' },
          { key: 'training_gpu_hours', label: 'GPU hours', current: 2.5, max: 10, unit: 'hours', period: 'month' },
        ],
      }),
    );
    render(wrap());
    expect(await screen.findByRole('meter', { name: 'Training jobs running usage' })).toHaveAttribute(
      'aria-valuetext',
      '1 of 2',
    );
    const hours = screen.getByRole('meter', { name: 'GPU hours this month usage' });
    expect(hours).toHaveAttribute('aria-valuenow', '2.5');
    expect(hours).toHaveAttribute('aria-valuetext', '2.5 h of 10.0 h');
    expect(screen.getByText('2.5 h')).toBeInTheDocument();
    expect(screen.getByText('GPU hours this month')).toBeInTheDocument();
  });

  it('formats GPU hours with one decimal', () => {
    expect(formatHours(0)).toBe('0.0');
    expect(formatHours(2.46)).toBe('2.5');
    expect(formatHours(12)).toBe('12.0');
  });

  it('formats bytes in binary units', () => {
    expect(formatBytes(512)).toBe('512 B');
    expect(formatBytes(1536)).toBe('1.50 KB');
    expect(formatBytes(25 * 1024 * 1024)).toBe('25.0 MB');
  });
});

describe('<UsagePlan> prediction tables', () => {
  it('shows the prediction-table and daily-row caps with their usage', async () => {
    const base = evaluation();
    getMock.mockResolvedValue({
      ...base,
      usage: [
        ...base.usage,
        { key: 'pred_sinks', label: 'Prediction sinks', current: 2, max: 5, unit: 'count' },
        { key: 'pred_sink_rows_today', label: 'Prediction rows kept today', current: 100000, max: 100000, unit: 'count', period: 'day' },
      ],
    });
    render(wrap());
    expect(await screen.findByRole('meter', { name: 'Prediction tables usage' })).toHaveAttribute('aria-valuenow', '2');
    expect(screen.getByRole('meter', { name: 'Prediction rows kept today usage' })).toHaveAttribute('aria-valuemax', '100000');
  });
});
