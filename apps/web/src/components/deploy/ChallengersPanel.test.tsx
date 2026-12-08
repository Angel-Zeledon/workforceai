import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import type { Challenger, ChallengerComparison, ChallengerList } from '@/api/types';
import { ChallengersPanel } from './ChallengersPanel';

const listMock = vi.fn();
const comparisonMock = vi.fn();
const promoteMock = vi.fn();
const addMock = vi.fn();
const removeMock = vi.fn();
const updateMock = vi.fn();

vi.mock('@/api/endpoints', () => ({
  challengersApi: {
    list: (id: string) => listMock(id),
    comparison: (id: string) => comparisonMock(id),
    promote: (id: string, cid: string) => promoteMock(id, cid),
    add: (id: string, body: unknown) => addMock(id, body),
    remove: (id: string, cid: string) => removeMock(id, cid),
    update: (id: string, cid: string, body: unknown) => updateMock(id, cid, body),
  },
  pipelinesApi: {
    list: () =>
      Promise.resolve([
        { id: 'p-champ', name: 'churn', version: 1 },
        { id: 'p-new', name: 'churn-new', version: 2 },
      ]),
  },
}));

const model = (name: string) => ({
  name,
  version: 1,
  algorithm: { id: 'lr', name: 'Logistic Regression' },
  recipe: { mode: 'base', variant_id: null, name: 'Base' },
  trial_id: null,
  run_id: null,
});

function challenger(over: Partial<Challenger> = {}): Challenger {
  return {
    id: 'c-1',
    deployment_id: 'd-1',
    pipeline_id: 'p-new',
    registered_model_version_id: null,
    label: 'New features',
    mode: 'split',
    split_percent: 20,
    former_champion: false,
    dropped_count: 0,
    created_at: '2026-11-30T00:00:00Z',
    model: model('churn-new'),
    ...over,
  };
}

function data(items: Challenger[]): ChallengerList {
  return {
    champion: model('churn'),
    items,
    limits: { max_challengers: 3, max_split_percent: 50, challengers: items.length, split_used: 20 },
  };
}

const comparison: ChallengerComparison = {
  days: 30,
  metric: 'accuracy',
  higher_is_better: true,
  min_actuals: 30,
  champion: {
    requests: 100,
    rows: 100,
    error_rate: 0,
    p50_latency_ms: 4,
    p95_latency_ms: 9,
    with_actuals: { n: 40, value: 0.8 },
    model: model('churn'),
  },
  challengers: [
    {
      ...challenger(),
      requests: 20,
      served_requests: 20,
      error_rate: 0,
      p50_latency_ms: 5,
      p95_latency_ms: 11,
      agreement_rate: 0.9,
      agreement_rows: 20,
      with_actuals: { n: 40, value: 0.9 },
      champion_same_requests: { n: 40, value: 0.8 },
      delta: 0.1,
      enough_actuals: true,
    },
  ],
  shadow_queue_dropped: 0,
};

function mount(props: Partial<React.ComponentProps<typeof ChallengersPanel>> = {}) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <MemoryRouter>
      <QueryClientProvider client={qc}>
        <ChallengersPanel
          deploymentId="d-1"
          workspaceId="w-1"
          championPipelineId="p-champ"
          canWrite
          isAdmin
          {...props}
        />
      </QueryClientProvider>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  listMock.mockResolvedValue(data([challenger()]));
  comparisonMock.mockResolvedValue(comparison);
  promoteMock.mockResolvedValue({ promoted: true });
});

describe('ChallengersPanel', () => {
  it('shows the challenger, its share and the comparison against the champion', async () => {
    mount();
    expect((await screen.findAllByText('New features')).length).toBeGreaterThan(0);
    expect(screen.getByText('Split 20%')).toBeInTheDocument();
    expect((await screen.findAllByText('90.0%')).length).toBe(2); // agreement and accuracy
    expect(screen.getByText('Better than the champion on the same requests')).toBeInTheDocument();
    expect(screen.getByText('1 of 3 challengers; 20% of 50% split used')).toBeInTheDocument();
  });

  it('follows the server verdict: a gap within the margin is no clear difference', async () => {
    const first = comparison.challengers[0]!;
    comparisonMock.mockResolvedValue({
      ...comparison,
      verdict_margin: 0.01,
      challengers: [{ ...first, delta: 0.005, verdict: 'no_clear_difference' }],
    });
    mount();
    expect(
      await screen.findByText('About the same as the champion (less than 1% apart on the same requests)'),
    ).toBeInTheDocument();
    expect(screen.queryByText('Better than the champion on the same requests')).toBeNull();
  });

  it('says nothing either way without enough shared outcomes', async () => {
    const first = comparison.challengers[0]!;
    comparisonMock.mockResolvedValue({
      ...comparison,
      challengers: [{ ...first, verdict: 'not_enough_data' }],
    });
    mount();
    await screen.findAllByText('New features');
    expect(screen.queryByText('Better than the champion on the same requests')).toBeNull();
  });

  it('promotes after a confirmation', async () => {
    const user = userEvent.setup();
    mount();
    await screen.findAllByText('New features');
    await user.click(screen.getByRole('button', { name: 'Promote to champion' }));
    expect(await screen.findByText('Make this model the champion?')).toBeInTheDocument();
    const buttons = screen.getAllByRole('button', { name: 'Promote to champion' });
    await user.click(buttons[buttons.length - 1]);
    await waitFor(() => expect(promoteMock).toHaveBeenCalledWith('d-1', 'c-1'));
    expect(await screen.findByText('Done. This model is now the champion.')).toBeInTheDocument();
  });

  it('tells a non-admin the promotion waits for approval', async () => {
    const user = userEvent.setup();
    promoteMock.mockResolvedValue({ promoted: false, approval: { id: 'a-1' } });
    mount({ isAdmin: false });
    await screen.findAllByText('New features');
    await user.click(screen.getByRole('button', { name: 'Promote to champion' }));
    expect(await screen.findByText(/once a workspace admin approves/)).toBeInTheDocument();
    const buttons = screen.getAllByRole('button', { name: 'Promote to champion' });
    await user.click(buttons[buttons.length - 1]);
    expect(
      await screen.findByText(/Promotion requested\. It waits for an admin/),
    ).toBeInTheDocument();
  });

  it('hides every control for a read-only member', async () => {
    mount({ canWrite: false });
    await screen.findAllByText('New features');
    expect(screen.queryByRole('button', { name: 'Promote to champion' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Add a challenger' })).toBeNull();
  });

  it('disables adding once the plan limit is reached', async () => {
    listMock.mockResolvedValue({
      ...data([challenger()]),
      limits: { max_challengers: 1, max_split_percent: 20, challengers: 1, split_used: 20 },
    });
    mount();
    await screen.findAllByText('New features');
    expect(screen.getByRole('button', { name: 'Add a challenger' })).toBeDisabled();
  });

  it('adds a shadow challenger from the dialog', async () => {
    const user = userEvent.setup();
    listMock.mockResolvedValue(data([]));
    addMock.mockResolvedValue(challenger({ mode: 'shadow', split_percent: 0 }));
    mount();
    const open = await screen.findAllByRole('button', { name: 'Add a challenger' });
    await user.click(open[0]);
    await user.selectOptions(await screen.findByLabelText('Model'), 'p-new');
    const buttons = screen.getAllByRole('button', { name: 'Add a challenger' });
    await user.click(buttons[buttons.length - 1]);
    await waitFor(() =>
      expect(addMock).toHaveBeenCalledWith('d-1', {
        pipeline_id: 'p-new',
        mode: 'shadow',
        split_percent: undefined,
        label: undefined,
      }),
    );
  });
});
