import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { PredictionLogsCard } from './PredictionLogsCard';

vi.mock('@/api/endpoints', () => ({
  deploymentsApi: {
    predictionLogs: async () => ({
      deployment_id: 'd1',
      limit: 25,
      offset: 0,
      items: [
        {
          id: 'l1',
          request_id: 'abcdef123456',
          created_at: '2026-12-01T10:00:00Z',
          n_rows: 2,
          latency_ms: 10,
          status: 'ok',
          error: null,
          request_sample: null,
          response_sample: null,
          user_id: null,
          trace_id: '4bf92f3577b34da6a3ce929d0e0e4736',
          model_version_id: 'ver-9',
          input_hash: 'f'.repeat(64),
        },
        { id: 'l2', request_id: 'zzzzzzzz', created_at: '2026-12-01T10:01:00Z', n_rows: 1, latency_ms: null, status: 'error', error: 'boom', request_sample: null, response_sample: null, user_id: null },
      ],
    }),
  },
}));

describe('PredictionLogsCard audit trail', () => {
  it('shows the trace, the model version and the input fingerprint of a call', async () => {
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <PredictionLogsCard deploymentId="d1" />
      </QueryClientProvider>,
    );
    const summary = await screen.findByText('4bf92f35…');
    await userEvent.click(summary);
    expect(screen.getByText('4bf92f3577b34da6a3ce929d0e0e4736')).toBeTruthy();
    expect(screen.getByText('ver-9')).toBeTruthy();
    expect(screen.getByText('f'.repeat(64))).toBeTruthy();
    // A row from before tracing existed has no trace: a dash, not a crash.
    expect(screen.getAllByText('—').length).toBeGreaterThan(0);
  });
});
