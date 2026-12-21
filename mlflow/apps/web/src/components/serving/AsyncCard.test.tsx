import { render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { expect, it, vi } from 'vitest';
import '@/i18n';
import { AsyncCard } from './AsyncCard';

const item = (id: string, error: { code: string | null; message: string }) => ({
  id, status: 'failed', created_at: '2026-12-20T10:00:00Z', n_rows: 1, callback_url: null, callback_status: null, error,
});

vi.mock('@/api/endpoints', async (orig) => ({
  ...(await orig<typeof import('@/api/endpoints')>()),
  deploymentsApi: { endpoint: () => Promise.resolve({ url: "http://x/predict", example_request: null }) },
  asyncPredictionsApi: {
    list: () =>
      Promise.resolve({
        items: [
          item('a', { code: 'deployment_not_serving', message: 'the deployment is not serving any more' }),
          item('b', { code: 'prediction_failed', message: "KeyError: 'edad'" }),
          item('c', { code: 'code_from_the_future', message: 'ValueError: could not convert' }),
        ],
      }),
  },
}));

it('says why a deferred prediction failed without exception text', async () => {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <AsyncCard deploymentId="d1" slug="s" />
    </QueryClientProvider>,
  );
  expect(await screen.findByText('The endpoint was stopped before this request ran.')).toBeInTheDocument();
  expect(screen.queryByText(/KeyError|ValueError/)).toBeNull();
});
