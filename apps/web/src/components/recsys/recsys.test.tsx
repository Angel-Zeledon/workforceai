import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { RecommendersBody } from './RecommendersBody';
import { guessColumns } from './recsysGuess';
import type { Recommender } from './recsysTypes';

const listMock = vi.fn();
const sourcesMock = vi.fn();
const createMock = vi.fn();
const removeMock = vi.fn();
const recommendMock = vi.fn();
const similarMock = vi.fn();

vi.mock('@/api/endpoints', () => ({
  recommendersApi: {
    list: () => listMock(),
    create: (...a: unknown[]) => createMock(...a),
    remove: (...a: unknown[]) => removeMock(...a),
    recommend: (...a: unknown[]) => recommendMock(...a),
    similar: (...a: unknown[]) => similarMock(...a),
  },
  dataSourcesApi: { list: () => sourcesMock() },
}));
vi.mock('@/hooks/useWorkspaceAccess', () => ({
  useWorkspaceAccess: () => ({ canWrite: true }),
}));

const scores = { precision: 0.2, recall: 0.5, hit_rate: 0.7, coverage: 0.9 };
const rec: Recommender = {
  id: 'r1',
  workspace_id: 'w1',
  data_source_id: 'd1',
  name: 'Shop suggestions',
  user_column: 'customer',
  item_column: 'product',
  value_column: null,
  time_column: null,
  method: 'als',
  k: 10,
  n_users: 240,
  n_items: 30,
  n_interactions: 1800,
  metrics: {
    method: 'als',
    evaluation: {
      k: 10,
      test_users: 240,
      split: 'random',
      model: scores,
      popularity: { precision: 0.05, recall: 0.1, hit_rate: 0.2, coverage: 0.3 },
      beats_popularity: true,
    },
    compared: null,
    notes: [],
    sampling: null,
  },
  created_at: '2026-12-07T10:00:00Z',
  created_by: 'u1',
  endpoint: '/api/v1/recommenders/r1/recommend',
};

function mount() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <RecommendersBody wsId="w1" />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  listMock.mockResolvedValue([rec]);
  sourcesMock.mockResolvedValue([
    {
      id: 'd1',
      name: 'orders',
      kind: 'csv_upload',
      config: { columns: ['customer_id', 'sku', 'qty', 'order_date'] },
    },
  ]);
});

describe('guessColumns', () => {
  it('finds customer, product, quantity and date by name', () => {
    expect(guessColumns(['order_date', 'customer_id', 'sku', 'qty'])).toEqual({
      user: 'customer_id',
      item: 'sku',
      value: 'qty',
      time: 'order_date',
    });
  });
  it('leaves unknown names empty', () => {
    expect(guessColumns(['a', 'b'])).toEqual({ user: '', item: '', value: '', time: '' });
  });
});

describe('<RecommendersBody>', () => {
  it('shows the test against best sellers', async () => {
    mount();
    expect(await screen.findByText('Shop suggestions')).toBeInTheDocument();
    expect(screen.getByText(/Better than offering everybody the best sellers/)).toBeInTheDocument();
  });

  it('warns when the model does not beat best sellers', async () => {
    const worse = structuredClone(rec);
    worse.metrics.evaluation!.beats_popularity = false;
    listMock.mockResolvedValue([worse]);
    mount();
    expect(await screen.findByText(/Not better than offering the best sellers/)).toBeInTheDocument();
  });

  it('tells a new customer apart from a known one', async () => {
    recommendMock.mockResolvedValue({
      user: 'zed',
      known: false,
      source: 'popular',
      items: [{ item: 'P1', score: 0.4 }],
    });
    const user = userEvent.setup();
    mount();
    await user.type(await screen.findByPlaceholderText('A customer from your table'), 'zed');
    await user.click(screen.getByRole('button', { name: 'Suggest' }));
    expect(await screen.findByText('New customer: showing the best sellers.')).toBeInTheDocument();
    expect(recommendMock).toHaveBeenCalledWith('r1', 'zed', 5);
    expect(screen.getByText('P1')).toBeInTheDocument();
  });

  it('builds one with guessed columns', async () => {
    listMock.mockResolvedValue([]);
    createMock.mockResolvedValue(rec);
    const user = userEvent.setup();
    mount();
    await user.click(await screen.findByRole('button', { name: 'Build a recommender' }));
    const dialog = await screen.findByRole('dialog');
    await user.type(within(dialog).getByPlaceholderText('Shop suggestions'), 'Mine');
    await user.selectOptions(await within(dialog).findByLabelText('Table of purchases'), 'd1');
    await user.click(within(dialog).getByRole('button', { name: 'Build' }));
    await waitFor(() => expect(createMock).toHaveBeenCalled());
    expect(createMock).toHaveBeenCalledWith(
      'w1',
      expect.objectContaining({
        name: 'Mine',
        data_source_id: 'd1',
        user_column: 'customer_id',
        item_column: 'sku',
        value_column: 'qty',
        time_column: 'order_date',
        method: 'auto',
      }),
    );
  });

  it('shows a build failure', async () => {
    listMock.mockResolvedValue([]);
    createMock.mockRejectedValue(new Error('boom'));
    const user = userEvent.setup();
    mount();
    await user.click(await screen.findByRole('button', { name: 'Build a recommender' }));
    const dialog = await screen.findByRole('dialog');
    await user.type(within(dialog).getByPlaceholderText('Shop suggestions'), 'Mine');
    await user.selectOptions(await within(dialog).findByLabelText('Table of purchases'), 'd1');
    await user.click(within(dialog).getByRole('button', { name: 'Build' }));
    expect(await within(dialog).findByRole('alert')).toBeInTheDocument();
  });

  it('deletes through the app dialog', async () => {
    removeMock.mockResolvedValue(undefined);
    const user = userEvent.setup();
    mount();
    await user.click(await screen.findByRole('button', { name: /Delete recommender/ }));
    const dialog = await screen.findByRole('dialog');
    await user.click(within(dialog).getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(removeMock).toHaveBeenCalledWith('r1'));
  });
});
