import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { TextResults } from '@/api/textEndpoints';
import { TextResultsPanel } from './TextResultsPanel';

const m = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('@/api/textEndpoints', async (orig) => ({
  ...(await orig<typeof import('@/api/textEndpoints')>()),
  textResultsApi: { get: m.get },
}));

const DATA: TextResults = {
  classes: ['billing', 'shipping'],
  matrix: [
    [8, 2],
    [1, 9],
  ],
  rows: 20,
  accuracy: 0.85,
  samples: [
    { text: 'Where is my parcel?', actual: 'shipping', predicted: 'billing', correct: false, top: [{ label: 'billing', p: 0.61 }, { label: 'shipping', p: 0.39 }] },
    { text: 'Quiero una factura', actual: 'billing', predicted: 'billing', correct: true, top: [{ label: 'billing', p: 0.97 }] },
  ],
  source_id: 's1',
  source_available: true,
  prep: { chars_truncated: 3, max_chars: 2000 },
};

function renderPanel() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <TextResultsPanel runId="r1" defaultTrialId="t1" trials={[{ id: 't1', label: 'Logistic Regression' }]} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  m.get.mockResolvedValue(DATA);
});

describe('TextResultsPanel', () => {
  it('shows sample predictions with their top classes, mistakes marked', async () => {
    renderPanel();
    const list = await screen.findByTestId('text-samples');
    const items = within(list).getAllByRole('listitem').filter((li) => li.tagName === 'LI' && li.closest('ul') === list);
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveTextContent('Where is my parcel?');
    expect(items[0]).toHaveTextContent('Said billing, it was shipping');
    expect(items[0]).toHaveTextContent('billing 61%');
    expect(items[1]).toHaveTextContent('Right: billing');
    expect(m.get).toHaveBeenCalledWith('r1', 't1');
  });

  it('gives the matrix a text alternative and a table', async () => {
    renderPanel();
    expect(await screen.findByTestId('text-matrix-summary')).toHaveTextContent('shipping read as billing');
    expect(screen.getByRole('table')).toBeInTheDocument();
    expect(screen.getByText(/85% right on 20 test texts/)).toBeInTheDocument();
  });

  it('tells what was cut', async () => {
    renderPanel();
    expect(await screen.findByTestId('text-results-notes')).toHaveTextContent('3 texts were longer than 2000 characters');
  });

  it('says plainly when the original file is gone', async () => {
    m.get.mockResolvedValue({ ...DATA, source_available: false, samples: [{ ...DATA.samples[0]!, text: null }] });
    renderPanel();
    expect(await screen.findByText(/original file is no longer here/)).toBeInTheDocument();
    expect(screen.getByText('(text not available)')).toBeInTheDocument();
  });

  it('shows a retry card on error', async () => {
    m.get.mockRejectedValue(new Error('boom'));
    renderPanel();
    expect(await screen.findByText('The text results could not be loaded')).toBeInTheDocument();
  });
});
