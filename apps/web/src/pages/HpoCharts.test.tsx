import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { useUIPrefs } from '@/state/uiPrefs';
import { CurvesPlot, HistoryPlot, ParallelPlot, ParetoPlot } from './HpoCharts';

vi.mock('react-plotly.js', () => ({
  default: ({ data, layout }: { data: unknown[]; layout: { paper_bgcolor?: string } }) => (
    <div data-testid="plot" data-traces={data.length} data-paper={layout.paper_bgcolor ?? ''} />
  ),
}));
class FakeResizeObserver {
  observe() {}
  disconnect() {}
}

beforeEach(() => vi.stubGlobal('ResizeObserver', FakeResizeObserver));
afterEach(() => {
  vi.unstubAllGlobals();
  useUIPrefs.setState({ theme: 'light' });
});

describe('HistoryPlot', () => {
  it('draws a named figure with a text summary', async () => {
    render(<HistoryPlot history={[{ number: 0, value: 0.5, best_so_far: 0.5, state: 'complete' }]} metric="AUC" />);
    expect(screen.getByRole('figure', { name: 'Progress' })).toBeInTheDocument();
    expect(await screen.findByTestId('plot')).toHaveAttribute('data-traces', '2');
    expect(screen.getByText(/1 finished trials; best result 0.5/)).toBeInTheDocument();
  });
  it('says when there is nothing to draw', () => {
    render(<HistoryPlot history={[]} />);
    expect(screen.getByText('Needs finished trials.')).toBeInTheDocument();
  });
  it('re-colours for the dark theme', async () => {
    useUIPrefs.setState({ theme: 'dark' });
    render(<HistoryPlot history={[{ number: 0, value: 1, best_so_far: 1, state: 'complete' }]} />);
    expect(await screen.findByTestId('plot')).toHaveAttribute('data-paper', 'rgba(0,0,0,0)');
  });
});

describe('CurvesPlot and ParetoPlot', () => {
  it('curves: one trace per trial, or a note when no trial reported', async () => {
    const { unmount } = render(<CurvesPlot curves={[{ number: 0, state: 'complete', steps: { '0': 1, '1': 2 } }]} />);
    expect(await screen.findByTestId('plot')).toHaveAttribute('data-traces', '1');
    unmount();
    render(<CurvesPlot curves={[]} />);
    expect(screen.getByText('No trial reported intermediate results.')).toBeInTheDocument();
  });
  it('pareto: shows the front against the others', async () => {
    const t = (n: number, v: number[]) => ({ id: `${n}`, study_id: 's', number: n, state: 'complete' as const, params: {}, values: v, metrics: {}, intermediate: {}, feasible: true, error: null });
    const all = [t(0, [1, 2]), t(1, [2, 1])];
    render(
      <ParetoPlot
        trials={all}
        front={[all[0]!]}
        objectives={[{ metric: 'a', direction: 'maximize' }, { metric: 'b', direction: 'minimize' }]}
      />,
    );
    expect(await screen.findByTestId('plot')).toHaveAttribute('data-traces', '2');
    expect(screen.getByText('1 trials on the Pareto front.')).toBeInTheDocument();
  });
});

describe('ParallelPlot', () => {
  const parallel = {
    params: ['lr', 'kind'],
    rows: [
      { number: 0, params: { lr: 0.1, kind: 'a' }, value: 0.5, state: 'complete' },
      { number: 1, params: { lr: 0.2, kind: 'b' }, value: 0.9, state: 'pruned' },
    ],
  };
  it('draws one line per trial and one axis per setting plus the result', () => {
    const { container } = render(<ParallelPlot parallel={parallel} maximize metric="AUC" />);
    expect(container.querySelectorAll('polyline')).toHaveLength(2);
    expect(container.querySelectorAll('line')).toHaveLength(3);
    expect(screen.getByRole('img', { name: /2 trials against AUC.*Best trial: 1/ })).toBeInTheDocument();
  });
  it('stays scrollable instead of squeezing the axes on a narrow screen', () => {
    const { container } = render(<ParallelPlot parallel={parallel} maximize metric="AUC" />);
    expect(container.firstElementChild).toHaveClass('overflow-x-auto');
    expect(screen.getByTestId('parallel-plot').getAttribute('width')).toBe(String(28 * 2 + 96 * 2));
  });
  it('uses theme-aware classes, not fixed colours, for axes and labels', () => {
    const { container } = render(<ParallelPlot parallel={parallel} maximize metric="AUC" />);
    expect(container.querySelector('line')?.getAttribute('class')).toMatch(/dark:stroke-/);
  });
  it('explains an empty plot', () => {
    render(<ParallelPlot parallel={{ params: [], rows: [] }} maximize metric="AUC" />);
    expect(screen.getByText('Needs finished trials.')).toBeInTheDocument();
  });
});
