import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { PredictTester } from './PredictTester';

vi.mock('@/api/endpoints', () => ({
  pipelinesApi: {
    inputSchema: vi.fn().mockResolvedValue({
      columns: [{ name: 'sepal length (cm)', dtype: 'float64' }],
      target: 'species',
      sample_row: { 'sepal length (cm)': 5.1 },
    }),
  },
  deploymentsApi: {
    predict: vi.fn().mockResolvedValue({
      deployment_id: 'd-1',
      endpoint_slug: 'iris-v1',
      predictions: [
        { index: 0, prediction: 1 },
        { index: 1, prediction: 2 },
      ],
      latency_ms: 3.14,
      request_id: 'req-abcdefgh-9999',
    }),
  },
}));

function wrap(children: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
}

describe('<PredictTester>', () => {
  it('seeds the textarea with a labelled example row from the training data', async () => {
    render(wrap(<PredictTester endpointSlug="iris-v1" pipelineId="p-1" />));
    const textarea = screen.getByLabelText(/rows/i) as HTMLTextAreaElement;
    await waitFor(() => expect(textarea.value).toContain('sepal length'));
    expect(screen.getByText(/example row taken from the training data/i)).toBeInTheDocument();
  });

  it('does not invent a sample row without a schema, and keeps Send disabled until it loads', async () => {
    render(wrap(<PredictTester endpointSlug="iris-v1" pipelineId="p-1" />));
    expect(screen.getByRole('button', { name: /send request/i })).toBeDisabled();
    await waitFor(() =>
      expect(screen.getByRole('button', { name: /send request/i })).toBeEnabled(),
    );
  });

  it('leaves the textarea empty when no pipeline is linked', () => {
    render(wrap(<PredictTester endpointSlug="iris-v1" />));
    expect((screen.getByLabelText(/rows/i) as HTMLTextAreaElement).value).toBe('');
  });

  it('surfaces a localized parse-error hint (not the browser message) for invalid JSON', async () => {
    render(wrap(<PredictTester endpointSlug="iris-v1" pipelineId="p-1" />));
    await waitFor(() =>
      expect(screen.getByRole('button', { name: /send request/i })).toBeEnabled(),
    );
    // userEvent.type treats `{` as a special char: fireEvent.change pastes raw invalid JSON.
    fireEvent.change(screen.getByLabelText(/rows/i), { target: { value: 'not json' } });
    expect(screen.getByRole('alert')).toHaveTextContent(/not valid JSON/i);
    expect(screen.queryByText(/Unexpected token/i)).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /send request/i })).toBeDisabled();
  });

  it('blocks sending when the deployment is not active', async () => {
    render(wrap(<PredictTester endpointSlug="iris-v1" pipelineId="p-1" active={false} />));
    await waitFor(() =>
      expect((screen.getByLabelText(/rows/i) as HTMLTextAreaElement).value).toContain('sepal'),
    );
    expect(screen.getByText(/not active/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /send request/i })).toBeDisabled();
  });

  it('renders predictions + latency after a successful response', async () => {
    const user = userEvent.setup();
    render(wrap(<PredictTester endpointSlug="iris-v1" pipelineId="p-1" />));
    const send = screen.getByRole('button', { name: /send request/i });
    await waitFor(() => expect(send).toBeEnabled());
    await user.click(send);
    // Response table renders: latency + both prediction rows.
    expect(await screen.findByText(/3\.1ms/)).toBeInTheDocument();
    expect(screen.getByText('Response')).toBeInTheDocument();
    expect(
      screen.getAllByRole('row').filter((r) => r.querySelector('td')).length,
    ).toBe(2);
  });
});
