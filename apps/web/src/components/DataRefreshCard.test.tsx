import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import type { AutoRefreshState } from '@/api/types';
import { DataRefreshCard } from './DataRefreshCard';

const m = vi.hoisted(() => ({
  get: vi.fn(),
  put: vi.fn(),
  accept: vi.fn(),
  access: { isAdmin: true, canWrite: true },
}));

vi.mock('@/api/endpoints', () => ({
  autoRefreshApi: { get: m.get, put: m.put, accept: m.accept },
}));
vi.mock('@/hooks/useWorkspaceAccess', () => ({ useWorkspaceAccess: () => m.access }));

function state(over: Partial<AutoRefreshState> = {}): AutoRefreshState {
  return {
    data_source_id: 'ds-1',
    refreshable: true,
    reason: null,
    last_refreshed_at: '2026-11-28T10:00:00Z',
    last_checked_at: '2026-11-29T03:00:00Z',
    last_status: 'ok',
    last_error_code: null,
    failures_in_a_row: 0,
    schedule: null,
    settings: {
      keep: 5,
      schema_policy: 'pause',
      notify: true,
      on_change: { retrain_deployment_ids: [], rerun_pipeline_ids: [], drift_check: false },
    },
    held: null,
    history: [],
    linked: { pipelines: [], deployments: [] },
    ...over,
  };
}

function renderCard() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <DataRefreshCard wsId="ws-1" dataSourceId="ds-1" />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  m.access.isAdmin = true;
  m.access.canWrite = true;
  m.get.mockResolvedValue(state());
});

describe('DataRefreshCard', () => {
  it('explains that an uploaded file has nothing to refresh', async () => {
    m.get.mockResolvedValue(state({ refreshable: false, reason: 'upload_not_refreshable' }));
    renderCard();
    expect(await screen.findByText(/nothing to fetch again/i)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Save' })).toBeNull();
  });

  it('saves a daily schedule with its options', async () => {
    m.put.mockResolvedValue(state());
    const user = userEvent.setup();
    renderCard();
    await user.selectOptions(await screen.findByLabelText('How often'), 'daily');
    await user.selectOptions(screen.getByLabelText('At (UTC hour)'), '5');
    await user.click(screen.getByRole('radio', { name: 'Use the new data anyway' }));
    await user.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(m.put).toHaveBeenCalledWith('ds-1', {
        frequency: 'daily',
        hour: 5,
        keep: 5,
        schema_policy: 'accept',
        notify: true,
        on_change: { retrain_deployment_ids: [], rerun_pipeline_ids: [], drift_check: false },
      }),
    );
    expect(await screen.findByText('Saved')).toBeInTheDocument();
  });

  it('lets a deployment be retrained only when it has guarded retraining', async () => {
    m.get.mockResolvedValue(
      state({
        linked: {
          pipelines: [{ id: 'p-1', name: 'churn', version: 2, project_id: 'pr-1' }],
          deployments: [
            { id: 'd-1', slug: 'churn-api', status: 'active', has_retrain_schedule: true },
            { id: 'd-2', slug: 'other-api', status: 'active', has_retrain_schedule: false },
          ],
        },
      }),
    );
    const linked = {
      pipelines: [{ id: 'p-1', name: 'churn', version: 2, project_id: 'pr-1' }],
      deployments: [
        { id: 'd-1', slug: 'churn-api', status: 'active', has_retrain_schedule: true },
        { id: 'd-2', slug: 'other-api', status: 'active', has_retrain_schedule: false },
      ],
    };
    m.put.mockResolvedValue(state({ linked }));
    const user = userEvent.setup();
    renderCard();
    const ok = await screen.findByRole('checkbox', { name: /Retrain these deployments.*churn-api/ });
    const blocked = screen.getByRole('checkbox', { name: /Retrain these deployments.*other-api/ });
    expect(ok).toBeEnabled();
    expect(blocked).toBeDisabled();
    expect(screen.getAllByText('Set up guarded retraining on this deployment first.')).toHaveLength(1);
    await user.click(ok);
    await user.click(screen.getByRole('checkbox', { name: /Run these pipelines again.*churn/ }));
    await user.click(screen.getByRole('checkbox', { name: /Check drift/ }));
    await user.selectOptions(screen.getByLabelText('How often'), 'hourly');
    await user.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(m.put).toHaveBeenCalledWith(
        'ds-1',
        expect.objectContaining({
          frequency: 'hourly',
          on_change: {
            retrain_deployment_ids: ['d-1'],
            rerun_pipeline_ids: ['p-1'],
            drift_check: true,
          },
        }),
      ),
    );
    expect(screen.getByRole('link', { name: 'churn' })).toHaveAttribute(
      'href',
      '/workspaces/ws-1/projects/pr-1/pipeline-studio/p-1',
    );
    expect(screen.getByRole('link', { name: 'churn-api' })).toHaveAttribute('href', '/deployments/d-1');
  });

  it('shows a held version with its column changes and accepts it', async () => {
    const held = {
      id: 'v-3',
      version: 3,
      created_at: '2026-11-29T03:05:00Z',
      row_count: 10,
      byte_count: 100,
      columns: 2,
      status: 'held' as const,
      trigger: 'schedule',
      schema_changes: [
        { kind: 'removed' as const, column: 'city' },
        { kind: 'renamed' as const, column: 'cost', to_column: 'price' },
        { kind: 'type_changed' as const, column: 'age', from: 'number', to: 'text' },
      ],
      has_file: true,
    };
    m.get.mockResolvedValue(state({ held, history: [held] }));
    m.accept.mockResolvedValue(state());
    const user = userEvent.setup();
    renderCard();
    expect(await screen.findByText('New data is on hold')).toBeInTheDocument();
    expect(screen.getAllByText('Removed city').length).toBeGreaterThan(0);
    expect(screen.getAllByText('cost is now price').length).toBeGreaterThan(0);
    expect(screen.getAllByText('age changed from number to text').length).toBeGreaterThan(0);
    await user.click(screen.getByRole('button', { name: 'Use this version' }));
    await waitFor(() => expect(m.accept).toHaveBeenCalledWith('ds-1', 'v-3'));
  });

  it('reports a failing refresh with the reason in plain words', async () => {
    m.get.mockResolvedValue(
      state({ last_status: 'error', last_error_code: 'ssl_failed', failures_in_a_row: 3 }),
    );
    renderCard();
    expect(await screen.findByText(/Failing \(3 in a row\)/)).toBeInTheDocument();
    expect(screen.getByText(/secure \(SSL\/TLS\) connection failed/i)).toBeInTheDocument();
  });

  it('is read-only for people who are not workspace admins', async () => {
    m.access.isAdmin = false;
    renderCard();
    expect(await screen.findByLabelText('How often')).toBeDisabled();
    expect(screen.queryByRole('button', { name: 'Save' })).toBeNull();
  });

  it('shows the next run and the history', async () => {
    m.get.mockResolvedValue(
      state({
        schedule: {
          id: 's-1',
          enabled: true,
          frequency: 'weekly',
          hour: 4,
          weekday: 2,
          schedule: { cron: '5 4 * * wed' },
          next_run_at: '2026-12-02T04:05:00Z',
          last_run_at: null,
          last_status: null,
        },
        history: [
          {
            id: 'v-1',
            version: 1,
            created_at: '2026-11-28T10:00:00Z',
            row_count: 1200,
            byte_count: 10,
            columns: 3,
            status: 'active',
            trigger: 'create',
            schema_changes: [{ kind: 'added', column: 'vip' }],
            has_file: true,
          },
        ],
      }),
    );
    renderCard();
    expect(await screen.findByLabelText('How often')).toHaveValue('weekly');
    expect(screen.getByLabelText('On')).toHaveValue('2');
    expect(screen.getByLabelText('At (UTC hour)')).toHaveValue('4');
    expect(screen.getByText('Added vip')).toBeInTheDocument();
    expect(screen.getByText('When added')).toBeInTheDocument();
  });
});
