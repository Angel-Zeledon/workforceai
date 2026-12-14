import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { useUIPrefs } from '@/state/uiPrefs';
import { TuneHistorySection } from './TrialDetail';

interface Trace {
  x?: number[];
  y?: number[];
  name?: string;
}
interface FakePlotProps {
  data: Trace[];
  layout: { xaxis?: { title?: { text?: string }; gridcolor?: string }; font?: { color?: string } };
}

// Render the plotted series as text so the test sees exactly what is drawn.
vi.mock('react-plotly.js', () => ({
  default: ({ data, layout }: FakePlotProps) => (
    <div data-testid="plot">
      <span data-testid="x-title">{layout.xaxis?.title?.text}</span>
      <span data-testid="colors">{`${layout.xaxis?.gridcolor} ${layout.font?.color}`}</span>
      {data
        .filter((t) => t.name)
        .map((t) => (
          <span key={t.name} data-testid={`trace-${t.name}`}>
            {JSON.stringify({ x: t.x, y: t.y })}
          </span>
        ))}
    </div>
  ),
}));

describe('TuneHistorySection', () => {
  afterEach(() => useUIPrefs.setState({ theme: 'light' }));

  it('uses dark-theme grid and text colours in dark mode', async () => {
    const params = {
      _tuning: { method: 'optuna' },
      _cv_history: { mean_test_score: [0.5], std_test_score: [0], params: [{}] },
    };
    const { unmount } = render(<TuneHistorySection params={params} />);
    // Plotly loads lazily (LazyPlot), so await the chart.
    expect(await screen.findByTestId('colors')).toHaveTextContent('#e4e4e7 #52525b');
    unmount();
    useUIPrefs.setState({ theme: 'dark' });
    render(<TuneHistorySection params={params} />);
    expect(await screen.findByTestId('colors')).toHaveTextContent('#3f3f46 #a1a1aa');
  });

  it('plots the stored Bayesian history and summarises the run', async () => {
    render(
      <TuneHistorySection
        params={{
          _tuning: {
            method: 'optuna',
            n_trials: 5,
            timeout: 60,
            trials_run: 3,
            stopped_by_timeout: true,
          },
          _cv_history: {
            mean_test_score: [0.8, null, 0.9],
            std_test_score: [0.01, null, 0.02],
            params: [{ max_depth: 2 }, { max_depth: 9 }, { max_depth: 4 }],
            state: ['complete', 'fail', 'complete'],
          },
          _best_params: { max_depth: 4 },
        }}
      />,
    );
    expect(
      screen.getByText(/Bayesian search \(optuna\): 3 of 5 trials ran, stopped by the 60s timeout/),
    ).toBeInTheDocument();
    expect(screen.getByText(/1 failed and not plotted/)).toBeInTheDocument();
    expect(await screen.findByTestId('x-title')).toHaveTextContent('Trial');
    expect(JSON.parse(screen.getByTestId('trace-CV score').textContent ?? '')).toEqual({
      x: [1, 3],
      y: [0.8, 0.9],
    });
    expect(JSON.parse(screen.getByTestId('trace-Best so far').textContent ?? '')).toEqual({
      x: [1, 3],
      y: [0.8, 0.9],
    });
    expect(screen.getByText('max_depth')).toBeInTheDocument();
  });

  it('shows an empty state, not a chart, when no history was stored', () => {
    render(<TuneHistorySection params={{ _tuning: { method: 'optuna' } }} />);
    expect(screen.queryByTestId('plot')).not.toBeInTheDocument();
    expect(screen.getByText('No optimisation history was recorded for this trial.')).toBeInTheDocument();
    expect(screen.getByText('Best params unavailable for this trial.')).toBeInTheDocument();
  });

  it('keeps the iteration axis for random search', async () => {
    render(
      <TuneHistorySection
        params={{
          _tuning: { method: 'random' },
          _cv_history: { mean_test_score: [0.5], std_test_score: [0], params: [{}] },
        }}
      />,
    );
    expect(screen.getByText('Random search')).toBeInTheDocument();
    expect(await screen.findByTestId('x-title')).toHaveTextContent('Iteration');
  });
});
