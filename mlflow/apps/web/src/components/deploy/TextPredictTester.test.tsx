import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { TextPredictTester, topLabels } from './TextPredictTester';

const m = vi.hoisted(() => ({ predict: vi.fn() }));
vi.mock('@/api/textEndpoints', async (orig) => ({
  ...(await orig<typeof import('@/api/textEndpoints')>()),
  textPredictApi: { predict: m.predict },
}));

function renderTester(active = true) {
  const qc = new QueryClient({ defaultOptions: { mutations: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <TextPredictTester endpointSlug="tickets" column="ticket" maxChars={2000} active={active} />
    </QueryClientProvider>,
  );
}

beforeEach(() => vi.clearAllMocks());

describe('TextPredictTester', () => {
  it('sorts the likeliest labels first', () => {
    expect(topLabels({ a: 0.1, b: 0.7, c: 0.2, d: 0.05 })).toEqual([['b', 0.7], ['c', 0.2], ['a', 0.1]]);
    expect(topLabels(undefined)).toEqual([]);
  });

  it('cannot send an empty text, sends the text under its own column', async () => {
    m.predict.mockResolvedValue({
      predictions: [{ index: 0, prediction: 'shipping', probabilities: { shipping: 0.8, billing: 0.2 } }],
      latency_ms: 12, text_truncated: [true], request_id: 'r',
    });
    renderTester();
    const send = screen.getByRole('button', { name: 'Classify' });
    expect(send).toBeDisabled();
    await userEvent.type(screen.getByLabelText('Text'), 'mi paquete no llega');
    await userEvent.click(send);
    await waitFor(() => expect(m.predict).toHaveBeenCalledWith('tickets', 'ticket', ['mi paquete no llega']));
    const answer = await screen.findByTestId('text-answer');
    expect(answer).toHaveTextContent('shipping');
    expect(answer).toHaveTextContent('shipping 80%');
    expect(answer).toHaveTextContent('was cut');
  });

  it('is disabled while the deployment is not serving', async () => {
    renderTester(false);
    await userEvent.type(screen.getByLabelText('Text'), 'hola');
    expect(screen.getByRole('button', { name: 'Classify' })).toBeDisabled();
  });

  it('shows a refused call in plain words', async () => {
    m.predict.mockRejectedValue({ isAxiosError: true, response: { status: 429, data: { code: 'text_predict_busy' } } });
    renderTester();
    await userEvent.type(screen.getByLabelText('Text'), 'hola');
    await userEvent.click(screen.getByRole('button', { name: 'Classify' }));
    expect(await screen.findByRole('alert')).toBeInTheDocument();
  });
});
