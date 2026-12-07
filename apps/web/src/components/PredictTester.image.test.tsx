import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { PredictTester } from './PredictTester';

const m = vi.hoisted(() => ({ endpoint: vi.fn() }));
vi.mock('@/api/endpoints', () => ({
  pipelinesApi: { inputSchema: vi.fn().mockResolvedValue({ columns: [], target: null, sample_row: {} }) },
  deploymentsApi: { endpoint: m.endpoint, predict: vi.fn() },
}));

function renderTester() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <PredictTester deploymentId="d1" endpointSlug="shoes" pipelineId="p1" />
    </QueryClientProvider>,
  );
}

beforeEach(() => vi.clearAllMocks());

describe('PredictTester kind', () => {
  it('shows the photo tester for a photo classifier', async () => {
    m.endpoint.mockResolvedValue({
      input_kind: 'image',
      image_limits: { max_images: 3, max_image_mb: 8 },
      columns: [],
    });
    renderTester();
    expect(await screen.findByLabelText('Photos to classify')).toBeInTheDocument();
    expect(screen.queryByLabelText(/Rows/)).not.toBeInTheDocument();
    expect(screen.getByText(/up to 3 photos of 8 MB each/)).toBeInTheDocument();
  });

  it('keeps the rows box for a table model', async () => {
    m.endpoint.mockResolvedValue({ input_kind: 'rows', columns: [{ name: 'a', dtype: 'int64' }] });
    renderTester();
    expect(await screen.findByLabelText(/Rows/)).toBeInTheDocument();
    expect(screen.queryByLabelText('Photos to classify')).not.toBeInTheDocument();
  });
});
