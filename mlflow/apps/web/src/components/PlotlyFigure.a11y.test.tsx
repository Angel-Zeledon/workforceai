import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useUIPrefs } from '@/state/uiPrefs';
import { plotlyTheme } from '@/hooks/usePlotlyTheme';
import { PlotlyFigure } from './PlotlyFigure';

interface FakePlotProps {
  layout: { title?: { font?: { color?: string } }; paper_bgcolor?: string };
}

vi.mock('react-plotly.js', () => ({
  default: ({ layout }: FakePlotProps) => (
    <div data-testid="plot">
      <span data-testid="svg-title-color">{layout.title?.font?.color ?? 'none'}</span>
      <span data-testid="paper">{layout.paper_bgcolor ?? 'none'}</span>
    </div>
  ),
}));

class FakeResizeObserver {
  observe() {}
  disconnect() {}
}

const FIGURE = {
  data: [{ type: 'bar', x: ['lr', 'rf'], y: [0.81, 0.93], name: 'AUC' }],
  layout: { title: { text: 'Model AUC' }, paper_bgcolor: '#fff' },
};

describe('PlotlyFigure accessibility', () => {
  beforeEach(() => vi.stubGlobal('ResizeObserver', FakeResizeObserver));
  afterEach(() => {
    vi.unstubAllGlobals();
    useUIPrefs.setState({ theme: 'light' });
  });

  it('exposes a named figure with a computed summary and hides the SVG', async () => {
    render(<PlotlyFigure figure={FIGURE} title="Comparison" />);
    const fig = screen.getByRole('figure', { name: 'Comparison' });
    expect(fig).toHaveAccessibleDescription(
      'Comparison: chart with 1 data series. AUC: 2 values; highest rf at 0.93, lowest lr at 0.81.',
    );
    expect((await screen.findByTestId('plot')).parentElement).toHaveAttribute('aria-hidden', 'true');
  });

  it('uses the layout title, then ariaLabel, as the name', () => {
    const { unmount } = render(<PlotlyFigure figure={FIGURE} ariaLabel="Fallback" />);
    expect(screen.getByRole('figure', { name: 'Model AUC' })).toBeInTheDocument();
    unmount();
    render(<PlotlyFigure figure={{ ...FIGURE, layout: {} }} ariaLabel="Fallback" />);
    expect(screen.getByRole('figure', { name: 'Fallback' })).toBeInTheDocument();
  });

  it('explains a failed chart in plain words, never the raw HTTP text', () => {
    const err = Object.assign(new Error('Request failed with status code 500'), {
      isAxiosError: true,
      response: { status: 500, data: { detail: 'boom' } },
    });
    render(<PlotlyFigure error={err} title="T" />);
    expect(screen.getByRole('alert')).not.toHaveTextContent('status code');
  });

  it('prefers a caller summary over the computed one', () => {
    render(<PlotlyFigure figure={FIGURE} title="T" summary="Two models; rf wins." />);
    expect(screen.getByRole('figure', { name: 'T' })).toHaveAccessibleDescription(
      'Two models; rf wins.',
    );
  });

  it('toggles a data table from the keyboard', async () => {
    const user = userEvent.setup();
    render(<PlotlyFigure figure={FIGURE} title="Comparison" />);
    const toggle = screen.getByRole('button', { name: 'View as table' });
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByRole('table')).not.toBeInTheDocument();

    toggle.focus();
    await user.keyboard('{Enter}');
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    expect(toggle).toHaveAccessibleName('Hide table');
    const table = screen.getByRole('table', { name: 'Data for Comparison' });
    const rows = within(table).getAllByRole('row');
    expect(rows.map((r) => r.textContent)).toEqual(['CategoryValue', 'lr0.81', 'rf0.93']);
    expect(document.getElementById(toggle.getAttribute('aria-controls')!)).toContainElement(table);

    await user.keyboard(' ');
    expect(screen.queryByRole('table')).not.toBeInTheDocument();
  });

  it('can hide the table toggle when the page already shows the data', () => {
    render(<PlotlyFigure figure={FIGURE} showDataTable={false} />);
    expect(screen.queryByRole('button', { name: 'View as table' })).not.toBeInTheDocument();
  });

  it('colours the titles from the plotly theme in dark mode', () => {
    useUIPrefs.setState({ theme: 'dark' });
    const dark = plotlyTheme(true);
    render(<PlotlyFigure figure={FIGURE} title="Comparison" caption="Higher is better" />);
    expect(screen.getByText('Comparison', { selector: 'div' })).toHaveStyle({ color: dark.strongColor });
    expect(screen.getByText('Higher is better')).toHaveStyle({ color: dark.fontColor });
    expect(screen.getByTestId('svg-title-color')).toHaveTextContent(dark.strongColor);
    expect(screen.getByTestId('paper')).toHaveTextContent('rgba(0,0,0,0)');
  });

  it('keeps the API figure colours in light mode', () => {
    render(<PlotlyFigure figure={FIGURE} />);
    expect(screen.getByTestId('svg-title-color')).toHaveTextContent('none');
    expect(screen.getByTestId('paper')).toHaveTextContent('#fff');
  });
});
