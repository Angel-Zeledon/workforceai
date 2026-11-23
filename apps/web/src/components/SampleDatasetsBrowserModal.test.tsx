import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { SampleDatasetsBrowserModal } from './SampleDatasetsBrowserModal';

const m = vi.hoisted(() => ({ catalog: vi.fn(), sources: vi.fn(), register: vi.fn() }));

vi.mock('@/api/endpoints', () => ({
  sampleDatasetsApi: { list: m.catalog, register: m.register },
  dataSourcesApi: { list: m.sources },
}));

const sample = (name: string, available = true) => ({
  name,
  data_types: 'numeric',
  default_task: 'Classification (Binary)',
  target_1: 'y',
  target_2: null,
  instances: 10,
  attributes: 3,
  has_missing: false,
  size_bytes: 1000,
  available,
});

beforeEach(() => {
  vi.clearAllMocks();
  m.catalog.mockResolvedValue([sample('iris'), sample('wine'), sample('gone', false)]);
  m.sources.mockResolvedValue([{ id: 'd1', name: 'my-iris', config: { sample_name: 'iris' } }]);
});

describe('SampleDatasetsBrowserModal', () => {
  it('disables samples already in the workspace and links to the data', async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <SampleDatasetsBrowserModal workspaceId="ws-1" open onClose={() => {}} />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    const already = await screen.findByRole(
      'button',
      { name: /already in your workspace|ya está en tu espacio/i },
      { timeout: 8000 },
    );
    expect(already).toBeDisabled();
    expect(screen.getAllByRole('button', { name: /add to workspace|agregar al espacio/i }).length).toBeGreaterThan(0);
    expect(screen.getByRole('link', { name: /go to your data|ir a tus datos/i })).toHaveAttribute(
      'href',
      '/workspaces/ws-1/datasets',
    );
    expect(m.register).not.toHaveBeenCalled();
  });
});
