import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { PredictTester } from './PredictTester';

const predictMock = vi.fn();

vi.mock('@/api/endpoints', () => ({
  pipelinesApi: {
    inputSchema: vi.fn().mockResolvedValue({
      columns: [{ name: 'income', dtype: 'float64' }],
      target: 'approved',
      sample_row: { income: 30 },
    }),
  },
  deploymentsApi: { predict: (...a: unknown[]) => predictMock(...a) },
}));

const BASE = { deployment_id: 'd-1', endpoint_slug: 'loans', latency_ms: 4, request_id: 'req-abcdefgh-1' };

function mount() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <PredictTester endpointSlug="loans" pipelineId="p-1" />
    </QueryClientProvider>,
  );
}

const send = async (user: ReturnType<typeof userEvent.setup>) => {
  await waitFor(() => expect(screen.getByRole('button', { name: /send request/i })).toBeEnabled());
  await user.click(screen.getByRole('button', { name: /send request/i }));
};

beforeEach(() => vi.clearAllMocks());

describe('<PredictTester> explain', () => {
  it('does not ask for explanations unless the box is ticked', async () => {
    predictMock.mockResolvedValue({ ...BASE, predictions: [{ index: 0, prediction: 'no' }] });
    const user = userEvent.setup();
    mount();
    await send(user);
    await waitFor(() => expect(predictMock).toHaveBeenCalledTimes(1));
    expect(predictMock.mock.calls[0]![1]).not.toHaveProperty('explain');
  });

  it('sends explain: true and shows the contributions of the first rows', async () => {
    predictMock.mockResolvedValue({
      ...BASE,
      predictions: [
        {
          index: 0,
          prediction: 'no',
          explanation: {
            index: 0,
            class: 'yes',
            value: 0.2,
            base_value: 0.3,
            method: 'tree',
            exact: true,
            additivity_gap: 0,
            contributions: [{ feature: 'income', value: 30, contribution: -0.1 }],
          },
        },
      ],
      explanation_info: { method: 'tree', rows_explained: 1, rows: 1, truncated: false, max_rows: 20, background_rows: 50 },
    });
    const user = userEvent.setup();
    mount();
    await user.click(screen.getByRole('checkbox', { name: 'Explain' }));
    await send(user);
    await waitFor(() => expect(predictMock).toHaveBeenCalledTimes(1));
    expect(predictMock.mock.calls[0]![1]).toMatchObject({ explain: true });
    const box = await screen.findByTestId('predict-explanations');
    expect(box).toHaveTextContent('income');
    expect(box).toHaveTextContent('Explained 1 row.');
  });

  it('shows the reason in words when the explanation could not be made', async () => {
    predictMock.mockResolvedValue({
      ...BASE,
      predictions: [{ index: 0, prediction: 'no' }],
      explanation_error: { code: 'explain_daily_limit', detail: 'limit' },
    });
    const user = userEvent.setup();
    mount();
    await user.click(screen.getByRole('checkbox', { name: 'Explain' }));
    await send(user);
    expect(await screen.findByTestId('explanation-error')).toHaveTextContent('daily limit');
  });
});
