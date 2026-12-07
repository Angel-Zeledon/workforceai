import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { DataSourcesSection } from '@/components/DataSourcesSection';
import { AddDataDialog } from '@/components/AddDataDialog';
import { ImageUseCaseCard } from './ImageUseCaseCard';

const m = vi.hoisted(() => ({
  list: vi.fn(),
  caps: vi.fn(),
  sample: vi.fn(),
}));

vi.mock('@/api/endpoints', () => ({
  dataSourcesApi: { list: m.list, remove: vi.fn(), usage: vi.fn() },
  connectionsApi: { kinds: vi.fn().mockResolvedValue({ kinds: [], catalogue: [] }) },
  secretsApi: { list: vi.fn().mockResolvedValue([]) },
}));
vi.mock('@/api/imageEndpoints', async (orig) => ({
  ...(await orig<typeof import('@/api/imageEndpoints')>()),
  imageSourcesApi: { capabilities: m.caps, sample: m.sample },
}));
vi.mock('@/components/AnalyzeDatasetModal', () => ({ AnalyzeDatasetModal: () => null }));
vi.mock('@/components/DatasetExploreModal', () => ({ DatasetExploreModal: () => null }));
vi.mock('@/components/SampleDatasetsBrowserModal', () => ({ SampleDatasetsBrowserModal: () => null }));
vi.mock('@/hooks/useWorkspaceAccess', () => ({
  useWorkspaceAccess: () => ({ canWrite: true, isAdmin: true }),
}));

const CAPS = {
  enabled: true,
  model_available: true,
  formats: ['jpg'],
  max_images: 10,
  max_zip_mb: 5,
  max_image_mb: 8,
  max_megapixels: 40,
  embed_minutes: 5,
  algorithms: [],
  predict: { max_images: 8, max_image_mb: 8 },
  model: null,
};

function Where() {
  return <div data-testid="where">{useLocation().pathname}</div>;
}

function wrap(ui: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/start']}>
        <Routes>
          <Route path="/start" element={ui} />
          <Route path="*" element={<Where />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  m.caps.mockResolvedValue(CAPS);
  m.list.mockResolvedValue([
    {
      id: 'img1',
      workspace_id: 'ws-1',
      name: 'Shoes',
      kind: 'images',
      description: null,
      config: { n_images: 24, size_bytes: 2048, classes: { red: 12, blue: 12 } },
      created_at: '',
      created_by: 'u',
    },
    {
      id: 'csv1',
      workspace_id: 'ws-1',
      name: 'sales.csv',
      kind: 'csv_upload',
      description: null,
      config: { rows: 10, size_bytes: 10, columns: ['a'] },
      created_at: '',
      created_by: 'u',
    },
  ]);
});

describe('Images in the data list', () => {
  it('lists an image source with a badge and links to its own page', async () => {
    wrap(<DataSourcesSection workspaceId="ws-1" />);
    const link = await screen.findByRole('link', { name: /Shoes/ });
    expect(link).toHaveAttribute('href', '/workspaces/ws-1/image-sources/img1');
    expect(link).toHaveTextContent('Images');
    expect(link).toHaveTextContent('24 images');
    expect(link).toHaveTextContent('2 classes');
    // A table keeps its table actions; the photo set has none of them.
    expect(screen.getAllByRole('link', { name: /Explore/ })).toHaveLength(1);
  });
});

describe('Add data dialog', () => {
  it('offers Images only where the server supports it', async () => {
    wrap(<AddDataDialog workspaceId="ws-1" open onClose={vi.fn()} />);
    expect(await screen.findByRole('radio', { name: 'Images' })).toBeInTheDocument();
  });

  it('hides Images when the server cannot classify photos', async () => {
    m.caps.mockResolvedValue({ ...CAPS, model_available: false });
    wrap(<AddDataDialog workspaceId="ws-1" open onClose={vi.fn()} />);
    await screen.findByRole('radio', { name: 'Upload a file' });
    await waitFor(() => expect(m.caps).toHaveBeenCalled());
    expect(screen.queryByRole('radio', { name: 'Images' })).not.toBeInTheDocument();
  });

  it('opens the photo upload from the Images tab', async () => {
    wrap(<AddDataDialog workspaceId="ws-1" open onClose={vi.fn()} />);
    await userEvent.click(await screen.findByRole('radio', { name: 'Images' }));
    expect(await screen.findByText('How to organise the ZIP')).toBeInTheDocument();
  });
});

describe('Use-case card', () => {
  it('creates the sample photos and opens them', async () => {
    m.sample.mockResolvedValue({ id: 'smp', name: 'x' });
    wrap(<ImageUseCaseCard workspaceId="ws-1" disabled={false} />);
    expect(screen.getByText('Classify product photos')).toBeInTheDocument();
    expect(screen.getByText(/synthetic fabric patterns generated for the demo/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /Try it/ }));
    await waitFor(() => expect(m.sample).toHaveBeenCalledWith('ws-1', 'Fabric patterns (sample)'));
    expect(await screen.findByTestId('where')).toHaveTextContent('/workspaces/ws-1/image-sources/smp');
  });

  it('is disabled for read-only roles', () => {
    wrap(<ImageUseCaseCard workspaceId="ws-1" disabled />);
    expect(screen.getByRole('button', { name: /Try it/ })).toBeDisabled();
  });
});
