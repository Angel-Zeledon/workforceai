import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import type { ImageCapabilities } from '@/api/imageEndpoints';
import { ImageUploadPanel, zipProblem } from './ImageUploadPanel';

const m = vi.hoisted(() => ({ upload: vi.fn(), sample: vi.fn() }));
vi.mock('@/api/imageEndpoints', async (orig) => ({
  ...(await orig<typeof import('@/api/imageEndpoints')>()),
  imageSourcesApi: { upload: m.upload, sample: m.sample },
}));

const CAPS: ImageCapabilities = {
  enabled: true,
  model_available: true,
  formats: ['jpg', 'png', 'webp'],
  max_images: 5000,
  max_zip_mb: 1,
  max_image_mb: 8,
  max_megapixels: 40,
  embed_minutes: 10,
  algorithms: [],
  predict: { max_images: 8, max_image_mb: 8 },
  model: null,
};

function Where() {
  return <div data-testid="where">{useLocation().pathname}</div>;
}

function renderPanel(onDone = vi.fn()) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/start']}>
        <Routes>
          <Route
            path="/start"
            element={<ImageUploadPanel workspaceId="ws-1" caps={CAPS} onDone={onDone} onCancel={vi.fn()} />}
          />
          <Route path="*" element={<Where />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return onDone;
}

const zip = (name = 'shoes.zip', size = 100) => new File([new Uint8Array(size)], name, { type: 'application/zip' });

beforeEach(() => vi.clearAllMocks());

describe('zipProblem', () => {
  it('accepts a ZIP within the cap and names the problem otherwise', () => {
    expect(zipProblem(zip(), CAPS)).toBeNull();
    expect(zipProblem(new File(['x'], 'a.rar'), CAPS)?.key).toBe('notZip');
    expect(zipProblem(zip('big.zip', 2 * 1024 * 1024), CAPS)).toMatchObject({ key: 'tooBig', values: { max: '1' } });
  });
});

describe('ImageUploadPanel', () => {
  it('explains the folder layout and the caps from the server', () => {
    renderPanel();
    expect(screen.getByText(/own folder/)).toBeInTheDocument();
    expect(screen.getByText(/red-shoes\//)).toBeInTheDocument();
    expect(screen.getByText(/Up to 5,000 photos, a ZIP of up to 1 MB/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Upload images' })).toBeDisabled();
  });

  it('refuses a file over the cap before uploading', async () => {
    renderPanel();
    fireEvent.change(screen.getByLabelText('ZIP file of photos'), {
      target: { files: [zip('big.zip', 2 * 1024 * 1024)] },
    });
    expect(await screen.findByRole('alert')).toHaveTextContent(/most allowed is 1 MB/);
    expect(screen.getByRole('button', { name: 'Upload images' })).toBeDisabled();
  });

  it('uploads the ZIP with the optional CSV and opens the new source', async () => {
    m.upload.mockResolvedValue({ id: 'src1', name: 'shoes' });
    const onDone = renderPanel();
    fireEvent.change(screen.getByLabelText('ZIP file of photos'), { target: { files: [zip()] } });
    const csv = new File(['file,label\na.jpg,red'], 'labels.csv', { type: 'text/csv' });
    fireEvent.change(screen.getByLabelText('CSV file with the class of each photo'), { target: { files: [csv] } });
    await userEvent.click(screen.getByRole('button', { name: 'Upload images' }));
    await waitFor(() => expect(m.upload).toHaveBeenCalled());
    const [ws, body, opts] = m.upload.mock.calls[0]!;
    expect(ws).toBe('ws-1');
    expect(body.name).toBe('shoes');
    expect(body.labels).toBe(csv);
    expect(typeof opts.onProgress).toBe('function');
    expect(onDone).toHaveBeenCalledWith('shoes');
    expect(await screen.findByTestId('where')).toHaveTextContent('/workspaces/ws-1/image-sources/src1');
  });

  it('shows a coded upload error in the interface language', async () => {
    m.upload.mockRejectedValue({ response: { status: 422, data: { code: 'images_zip_empty' } } });
    renderPanel();
    fireEvent.change(screen.getByLabelText('ZIP file of photos'), { target: { files: [zip()] } });
    await userEvent.click(screen.getByRole('button', { name: 'Upload images' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('The ZIP has no jpg, png or webp images.');
  });

  it('creates the sample set, says it is synthetic, and opens it', async () => {
    m.sample.mockResolvedValue({ id: 'smp', name: 'Fabric patterns (sample)' });
    renderPanel();
    expect(screen.getByText(/synthetic fabric patterns generated for the demo/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Try the sample images' }));
    await waitFor(() => expect(m.sample).toHaveBeenCalledWith('ws-1', 'Fabric patterns (sample)'));
    expect(await screen.findByTestId('where')).toHaveTextContent('/workspaces/ws-1/image-sources/smp');
  });
});
