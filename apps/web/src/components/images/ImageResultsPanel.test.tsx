import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ImageResults } from '@/api/imageEndpoints';
import { biggestMistake, cellShare, cellStyle, ImageResultsPanel } from './ImageResultsPanel';

const m = vi.hoisted(() => ({ get: vi.fn(), blob: vi.fn() }));
vi.mock('@/api/imageEndpoints', async (orig) => ({
  ...(await orig<typeof import('@/api/imageEndpoints')>()),
  imageResultsApi: { get: m.get },
  imageSourcesApi: { blob: m.blob },
}));

const DATA: ImageResults = {
  classes: ['cat', 'dog'],
  matrix: [
    [8, 2],
    [1, 9],
  ],
  rows: 20,
  accuracy: 0.85,
  cells: [
    {
      actual: 'cat',
      predicted: 'dog',
      count: 2,
      examples: [
        { sha256: 'h1', actual: 'cat', predicted: 'dog', confidence: 0.92 },
        { sha256: 'h2', actual: 'cat', predicted: 'dog', confidence: 0.6 },
      ],
    },
  ],
  top_mistakes: [{ sha256: 'h1', actual: 'cat', predicted: 'dog', confidence: 0.92 }],
  source_id: 's1',
  source_available: true,
};

function renderPanel() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <ImageResultsPanel
        runId="r1"
        defaultTrialId="t1"
        trials={[
          { id: 't1', label: 'Logistic Regression' },
          { id: 't2', label: 'K Neighbors' },
        ]}
      />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  m.get.mockResolvedValue(DATA);
  m.blob.mockResolvedValue(new Blob(['x']));
  URL.createObjectURL = vi.fn(() => 'blob:x');
  URL.revokeObjectURL = vi.fn();
});

describe('heatmap helpers', () => {
  it('shares are relative to the real class and shading grows with them', () => {
    expect(cellShare(2, 10)).toBe(0.2);
    expect(cellShare(0, 0)).toBe(0);
    expect(cellStyle(0, true)).toEqual({});
    expect(cellStyle(0.9, false).backgroundColor).toContain('220, 38, 38');
    expect(cellStyle(0.9, true).backgroundColor).toContain('37, 99, 235');
    expect(cellStyle(0.9, true).color).toBe('#ffffff');
    expect(cellStyle(0.1, true).color).toBeUndefined();
  });
  it('finds the biggest off-diagonal cell', () => {
    expect(biggestMistake(DATA)).toEqual({ actual: 'cat', predicted: 'dog', count: 2 });
    expect(biggestMistake({ classes: ['a'], matrix: [[3]] })).toBeNull();
  });
});

describe('ImageResultsPanel', () => {
  it('shows an accessible matrix, a text summary and the confident mistakes', async () => {
    renderPanel();
    expect(await screen.findByRole('table', { name: /Confusion matrix/ })).toBeInTheDocument();
    expect(screen.getByTestId('matrix-summary')).toHaveTextContent(/85\.0% correct on 20 test photos.*cat answered as dog, 2 times/);
    expect(screen.getByText('Most confident mistakes')).toBeInTheDocument();
    expect(await screen.findAllByText('Predicted dog, was cat, 92%')).not.toHaveLength(0);
    expect(m.get).toHaveBeenCalledWith('r1', 't1');
  });

  it('opens the photos behind a mistake cell with their confidence', async () => {
    renderPanel();
    await userEvent.click(await screen.findByRole('button', { name: 'Real cat, answered dog: 2. Show photos' }));
    const box = await screen.findByTestId('cell-examples');
    expect(within(box).getByText('Real cat, answered dog')).toBeInTheDocument();
    expect(within(box).getByText('Predicted dog, was cat, 92%')).toBeInTheDocument();
    expect(within(box).getByText('Predicted dog, was cat, 60%')).toBeInTheDocument();
  });

  it('opens a photo in the lightbox', async () => {
    renderPanel();
    const box = (await screen.findByText('Most confident mistakes')).closest('section') as HTMLElement;
    await userEvent.click(await within(box).findByRole('button', { name: /Open photo/ }));
    expect(await screen.findByRole('dialog')).toBeInTheDocument();
  });

  it('shows text only when the source photos are gone', async () => {
    m.get.mockResolvedValue({ ...DATA, source_id: null, source_available: false });
    renderPanel();
    expect(await screen.findByText(/original photos are no longer available/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Open photo/ })).not.toBeInTheDocument();
    expect(screen.getAllByText('Predicted dog, was cat, 92%').length).toBeGreaterThan(0);
  });

  it('shows the localised error with a retry', async () => {
    m.get.mockRejectedValue({ response: { status: 404, data: { code: 'run_is_not_an_image_run' } } });
    renderPanel();
    expect(await screen.findByText('This run was not trained on images.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument();
  });

  it('lets the user switch the model', async () => {
    renderPanel();
    await screen.findByRole('table');
    await userEvent.selectOptions(screen.getByLabelText('Model'), 't2');
    expect(m.get).toHaveBeenCalledWith('r1', 't2');
  });
});
