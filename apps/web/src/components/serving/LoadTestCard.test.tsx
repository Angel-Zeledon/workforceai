import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { LoadTestReport } from '@/api/types';
import { LoadTestCard } from './LoadTestCard';

const loadTestMock = vi.fn();

vi.mock('@/api/endpoints', () => ({
  servingApi: {
    loadTest: (id: string, body: unknown) => loadTestMock(id, body),
  },
}));

function report(over: Partial<LoadTestReport> = {}): LoadTestReport {
  return {
    requests: 50,
    ok: 48,
    errors: 2,
    concurrency: 5,
    duration_ms: 2500,
    rps: 19.2,
    latency_ms: { min: 3, mean: 21, p50: 18, p95: 64, p99: 97, max: 120 },
    backend: 'in_process',
    error_samples: ['HTTP 500: model failed'],
    at: '2026-12-08T10:00:00Z',
    ...over,
  };
}

function mount(last: LoadTestReport | null, canWrite = true, onDone = vi.fn()) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <LoadTestCard deploymentId="d-1" last={last} canWrite={canWrite} onDone={onDone} />
    </QueryClientProvider>,
  );
  return onDone;
}

beforeEach(() => loadTestMock.mockReset());

describe('LoadTestCard', () => {
  it('runs a load test with requests and concurrency and shows the report', async () => {
    loadTestMock.mockResolvedValue(report());
    const user = userEvent.setup();
    const onDone = mount(null);
    expect(screen.getByText('No load test yet.')).toBeInTheDocument();
    const requests = screen.getByLabelText('Requests');
    await user.clear(requests);
    await user.type(requests, '50');
    const concurrency = screen.getByLabelText('At the same time');
    await user.clear(concurrency);
    await user.type(concurrency, '5');
    await user.click(screen.getByRole('button', { name: 'Run load test' }));
    await waitFor(() => expect(loadTestMock).toHaveBeenCalledWith('d-1', { requests: 50, concurrency: 5 }));
    const result = await screen.findByRole('region', { name: 'Load test result' });
    expect(result).toHaveTextContent('18 ms');
    expect(result).toHaveTextContent('64 ms');
    expect(result).toHaveTextContent('97 ms');
    expect(result).toHaveTextContent('19.2');
    expect(result).toHaveTextContent('48 of 50 answered, 2 errors');
    expect(screen.getByText('HTTP 500: model failed')).toBeInTheDocument();
    expect(onDone).toHaveBeenCalled();
  });

  it('shows the last report from the API without running', () => {
    mount(report({ backend: 'dedicated', errors: 0, error_samples: [] }), false);
    expect(screen.queryByRole('button', { name: 'Run load test' })).not.toBeInTheDocument();
    expect(screen.getByRole('region', { name: 'Load test result' })).toHaveTextContent('dedicated runtime');
  });

  it('refuses an empty request count', async () => {
    const user = userEvent.setup();
    mount(null);
    await user.clear(screen.getByLabelText('Requests'));
    expect(screen.getByRole('button', { name: 'Run load test' })).toBeDisabled();
  });

  it('shows the server refusal (evaluation cap)', async () => {
    loadTestMock.mockImplementation(() => {
      const p = Promise.reject(new Error('At most 200 requests per load test in the evaluation.'));
      p.catch(() => {}); // the mutation handles it; keep the spy's bookkeeping from reporting it as unhandled
      return p;
    });
    const user = userEvent.setup();
    mount(null);
    await user.click(screen.getByRole('button', { name: 'Run load test' }));
    expect(await screen.findByRole('alert')).toBeInTheDocument();
  });
});
