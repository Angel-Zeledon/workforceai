import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import type { ImageSource as Src } from '@/api/imageEndpoints';
import { ImageSource } from './ImageSource';

const m = vi.hoisted(() => ({
  get: vi.fn(),
  caps: vi.fn(),
  startFeatures: vi.fn(),
  train: vi.fn(),
  remove: vi.fn(),
  images: vi.fn(),
  blob: vi.fn(),
  models: vi.fn(),
}));

vi.mock('@/api/imageEndpoints', async (orig) => ({
  ...(await orig<typeof import('@/api/imageEndpoints')>()),
  imageSourcesApi: {
    get: m.get,
    capabilities: m.caps,
    startFeatures: m.startFeatures,
    train: m.train,
    remove: m.remove,
    images: m.images,
    blob: m.blob,
  },
}));
vi.mock('@/api/endpoints', () => ({ describeApi: { models: m.models } }));
vi.mock('@/hooks/useWorkspaceAccess', () => ({
  useWorkspaceAccess: () => ({ canWrite: true, isAdmin: true }),
}));

const CAPS = {
  enabled: true,
  model_available: true,
  formats: ['jpg', 'png', 'webp'],
  max_images: 5000,
  max_zip_mb: 200,
  max_image_mb: 8,
  max_megapixels: 40,
  embed_minutes: 10,
  algorithms: ['lr', 'knn'],
  predict: { max_images: 8, max_image_mb: 8 },
  model: null,
};

function source(over: Partial<Src> = {}): Src {
  return {
    id: 's1',
    workspace_id: 'ws-1',
    name: 'Shoes',
    description: null,
    kind: 'images',
    created_at: '',
    n_images: 24,
    classes: [
      { label: 'red', count: 20, preview: ['a1', 'a2'] },
      { label: 'blue', count: 1, preview: ['b1'] },
    ],
    warnings: [
      { code: 'too_few_per_class', count: 1, examples: ['blue'], min: 10 },
      { code: 'duplicate_in_class', count: 2, examples: ['x.jpg'] },
    ],
    ignored_entries: 0,
    size_bytes: 2048,
    features: null,
    ...over,
  };
}

function Where() {
  const l = useLocation();
  return <div data-testid="where">{l.pathname}</div>;
}

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/workspaces/ws-1/image-sources/s1']}>
        <Routes>
          <Route path="/workspaces/:wsId/image-sources/:sourceId" element={<ImageSource />} />
          <Route path="*" element={<Where />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  m.caps.mockResolvedValue(CAPS);
  m.get.mockResolvedValue(source());
  m.models.mockResolvedValue([
    { id: 'lr', name: 'Logistic Regression' },
    { id: 'knn', name: 'K Neighbors' },
  ]);
  m.blob.mockResolvedValue(new Blob(['x']));
  URL.createObjectURL = vi.fn(() => 'blob:x');
  URL.revokeObjectURL = vi.fn();
});

describe('ImageSource page', () => {
  it('shows counts, the steps, warnings by severity and a preview per class', async () => {
    renderPage();
    expect(await screen.findByRole('heading', { name: 'Shoes' })).toBeInTheDocument();
    expect(screen.getByText(/24 images/)).toBeInTheDocument();
    expect(screen.getByRole('list', { name: 'Steps to a classifier' })).toBeInTheDocument();
    // The class with more photos than its preview offers has "Show all".
    expect(screen.getByRole('button', { name: 'Show all photos of red' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Show all photos of blue' })).not.toBeInTheDocument();
    // Warnings needing attention open by default and list their text.
    expect(await screen.findByText(/fewer than 10 photos/)).toBeInTheDocument();
    expect(screen.getByText(/1 needs attention/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Prepare images' })).toBeEnabled();
  });

  it('starts preparing the images', async () => {
    m.startFeatures.mockResolvedValue({ job_id: 'j', features: {} });
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'Prepare images' }));
    await waitFor(() => expect(m.startFeatures).toHaveBeenCalledWith('s1'));
  });

  it('shows progress with a real speed while preparing', async () => {
    m.get.mockResolvedValue(
      source({
        features: { status: 'running', job_id: 'j', done: 30, total: 600, images_per_s: 5 },
      }),
    );
    renderPage();
    expect(await screen.findByText('30 of 600 images prepared')).toBeInTheDocument();
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '5');
    expect(screen.getByText(/About 2 minutes left/)).toBeInTheDocument();
    // No train button until the images are ready.
    expect(screen.queryByRole('button', { name: 'Train classifier' })).not.toBeInTheDocument();
  });

  it('says why preparing failed, localised, and offers to continue', async () => {
    m.get.mockResolvedValue(
      source({
        features: {
          status: 'failed',
          job_id: 'j',
          done: 10,
          total: 24,
          error: { code: 'image_embed_time_budget', done: 10, total: 24 },
        },
      }),
    );
    renderPage();
    expect(await screen.findByText(/used up the time the evaluation allows \(10 of 24 done\)/)).toBeInTheDocument();
    expect(screen.getByText(/continues where it stopped/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Continue preparing' })).toBeEnabled();
  });

  it('trains and opens the run page', async () => {
    m.get.mockResolvedValue(
      source({ features: { status: 'ready', job_id: 'j', done: 24, total: 24, embedded: 24, seconds: 9 } }),
    );
    m.train.mockResolvedValue({ run_id: 'r9', project_id: 'p', pipeline_spec_id: 'ps', experiment_id: 'e', features_data_source_id: 'f' });
    renderPage();
    // Algorithms use the catalogue's names.
    expect(await screen.findByText('Logistic Regression')).toBeInTheDocument();
    expect(screen.getByText('K Neighbors')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Train classifier' }));
    await waitFor(() => expect(m.train).toHaveBeenCalledWith('s1'));
    expect(await screen.findByTestId('where')).toHaveTextContent('/runs/r9');
  });

  it('shows the train error (features not ready) instead of failing silently', async () => {
    m.get.mockResolvedValue(source({ features: { status: 'ready', job_id: 'j', done: 24, total: 24 } }));
    m.train.mockRejectedValue({
      response: { status: 409, data: { code: 'image_features_not_ready', detail: 'x' } },
    });
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'Train classifier' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/Prepare the images first/);
  });

  it('notes that images are unavailable and disables the action', async () => {
    m.caps.mockResolvedValue({ ...CAPS, model_available: false });
    renderPage();
    expect(await screen.findByText(/not available on this server/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Prepare images' })).toBeDisabled();
  });

  it('confirms before deleting and goes back to the data list', async () => {
    m.remove.mockResolvedValue(undefined);
    renderPage();
    await screen.findByRole('heading', { name: 'Shoes' });
    await userEvent.click(screen.getByRole('button', { name: /more actions|actions|more/i }));
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Delete images' }));
    expect(await screen.findByText('Delete these images?')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(m.remove).toHaveBeenCalledWith('s1'));
    expect(await screen.findByTestId('where')).toHaveTextContent('/workspaces/ws-1/datasets');
  });

  it('shows a gone page for a deleted source', async () => {
    m.get.mockRejectedValue({ response: { status: 404, data: { code: 'image_source_not_found' } } });
    renderPage();
    expect(await screen.findByText('This set of images no longer exists')).toBeInTheDocument();
  });
});
