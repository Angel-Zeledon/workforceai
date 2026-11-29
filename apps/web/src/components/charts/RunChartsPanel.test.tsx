import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

vi.mock('@/api/endpoints', () => ({ runsApi: { trialPlot: vi.fn() } }));
vi.mock('react-plotly.js', () => ({ default: () => null }));

import { runsApi } from '@/api/endpoints';

import { RunChartsPanel } from './RunChartsPanel';

const t = (id: string, over: Record<string, unknown> = {}) => ({
  id,
  name: `Model ${id}`,
  model_id: id,
  status: 'succeeded',
  has_artifact: true,
  metrics: { Accuracy: 0.9 },
  ...over,
});

function panel(task: string, trials: unknown[]) {
  const data = {
    runId: 'r1',
    task,
    ranked: trials,
    items: trials,
    nameOf: (x: { name: string }) => x.name,
    best: trials[0],
    primary: 'Accuracy',
    trials: { isLoading: false },
  };
  const qc = new QueryClient();
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <RunChartsPanel data={data as never} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('RunChartsPanel', () => {
  beforeEach(() => {
    vi.stubGlobal(
      'ResizeObserver',
      class {
        observe() {}
        unobserve() {}
        disconnect() {}
      },
    );
    vi.mocked(runsApi.trialPlot).mockReset();
  });

  it('shows one card per successful model, best first, with rank and metric', async () => {
    vi.mocked(runsApi.trialPlot).mockResolvedValue({ figure: { data: [], layout: {} } } as never);
    panel('classification', [t('a'), t('b'), t('c', { status: 'failed' }), t('d', { has_artifact: false })]);
    const cards = screen.getAllByTestId('chart-card');
    expect(cards).toHaveLength(2);
    expect(within(cards[0]!).getByText('Model a')).toBeInTheDocument();
    expect(within(cards[0]!).getByText(/Rank #1/)).toBeInTheDocument();
    expect(within(cards[1]!).getByText(/Rank #2/)).toBeInTheDocument();
    await waitFor(() => expect(runsApi.trialPlot).toHaveBeenCalledWith('r1', 'a', 'confusion_matrix'));
    expect(runsApi.trialPlot).toHaveBeenCalledWith('r1', 'b', 'confusion_matrix');
  });

  it('says in one line why a model has no chart, without a broken image', async () => {
    vi.mocked(runsApi.trialPlot).mockImplementation(async (_r, id) => {
      if (id === 'b') throw new Error('Not enough classes');
      return { figure: { data: [], layout: {} } } as never;
    });
    panel('classification', [t('a'), t('b')]);
    expect(await screen.findByText(/could not be made/i)).toBeInTheDocument();
    expect(screen.getAllByTestId('chart-card')).toHaveLength(2);
    expect(screen.getByRole('button', { name: /enlarge confusion matrix of model a/i })).toBeInTheDocument();
  });

  it('offers only the kinds of the run task', () => {
    vi.mocked(runsApi.trialPlot).mockResolvedValue({ figure: { data: [], layout: {} } } as never);
    panel('regression', [t('a')]);
    const select = screen.getByLabelText('Chart') as HTMLSelectElement;
    const labels = [...select.options].map((o) => o.textContent);
    expect(labels).toContain('Residuals vs. predicted');
    expect(labels).not.toContain('ROC curve');
  });

  it('explains an empty run', () => {
    panel('classification', [t('c', { status: 'failed' })]);
    expect(screen.getByText(/no model has finished training/i)).toBeInTheDocument();
  });
});
