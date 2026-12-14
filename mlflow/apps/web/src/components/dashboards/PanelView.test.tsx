import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { PanelResult } from '@/api/dashboardTypes';
import { PanelView, type PanelActions } from '@/components/dashboards/PanelView';

vi.mock('@/api/dashboardsDepth', async (orig) => ({
  ...(await orig<typeof import('@/api/dashboardsDepth')>()),
  dashboardsDepthApi: {
    map: vi.fn().mockResolvedValue({
      viewBox: [0, 0, 100, 50],
      features: [
        { id: 'DE', a3: 'DEU', name: 'Germany', d: 'M0 0 L10 0 L10 10 Z' },
        { id: 'FR', a3: 'FRA', name: 'France', d: 'M20 0 L30 0 L30 10 Z' },
      ],
    }),
  },
}));

const BASE = { width: 6, height: 2, error: null } as const;
const SERIES = { x: 'month', series: ['sales', 'cost'], columns: ['month', 'sales', 'cost'], kinds: { month: 'categorical', sales: 'numeric', cost: 'numeric' }, rows: [['Jan', 10, 4], ['Feb', 20, 5], ['Mar', 15, 6]] };

const FIXTURES: PanelResult[] = [
  { ...BASE, id: 'kpi', kind: 'kpi', title: 'KPI panel', value: 1234, label: 'sales' },
  { ...BASE, id: 'gauge', kind: 'gauge', title: 'Gauge panel', value: 70, min: 0, max: 100, tone: 'good' },
  { ...BASE, id: 'table', kind: 'table', title: 'Table panel', columns: ['region', 'sales'], kinds: { region: 'categorical', sales: 'numeric' }, rows: [['EU', 5], ['US', 9]], cell_tones: [[null, 'bad'], [null, null]] },
  { ...BASE, id: 'bar', kind: 'bar', title: 'Bar panel', ...SERIES },
  { ...BASE, id: 'line', kind: 'line', title: 'Line panel', ...SERIES },
  { ...BASE, id: 'area', kind: 'area', title: 'Area panel', ...SERIES },
  { ...BASE, id: 'sbar', kind: 'stacked_bar', title: 'Stacked bar panel', ...SERIES },
  { ...BASE, id: 'sarea', kind: 'stacked_area', title: 'Stacked area panel', ...SERIES },
  { ...BASE, id: 'combo', kind: 'combo', title: 'Combo panel', ...SERIES, line_series: ['cost'] },
  { ...BASE, id: 'pie', kind: 'pie', title: 'Pie panel', ...SERIES },
  { ...BASE, id: 'funnel', kind: 'funnel', title: 'Funnel panel', ...SERIES, steps: [{ label: 'Visit', value: 100, pct_first: 1, pct_prev: null }, { label: 'Buy', value: 25, pct_first: 0.25, pct_prev: 0.25 }] },
  { ...BASE, id: 'scatter', kind: 'scatter', title: 'Scatter panel', x: 'a', series: ['b'], columns: ['a', 'b'], rows: [[1, 2]], points: [{ x: 1, y: 2, label: 'p1' }, { x: 3, y: 1, label: null }], truncated_points: true },
  { ...BASE, id: 'heat', kind: 'heatmap', title: 'Heat panel', columns: ['y', 'x', 'v'], rows: [], heat: { x_label: 'x', y_label: 'y', value_label: 'v', xs: ['A', 'B'], ys: ['r1'], values: [[1, null]] } },
  { ...BASE, id: 'ret', kind: 'retention', title: 'Retention panel', columns: [], rows: [], heat: { x_label: 'week', y_label: 'cohort', value_label: 'retained', xs: ['W0', 'W1'], ys: ['Jan'], values: [[100, 42.5]], percent: true } },
  { ...BASE, id: 'map', kind: 'map', title: 'Map panel', x: 'country', series: ['sales'], columns: ['country', 'sales'], rows: [['DE', 5]], map_region: 'world', regions: [{ id: 'DE', name: 'Germany', value: 5 }], unmatched: 2 },
  { ...BASE, id: 'text', kind: 'text', title: '', text: 'Plain note' },
];

function wrap(panel: PanelResult, props: Partial<Parameters<typeof PanelView>[0]> = {}) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <PanelView panel={panel} locale="en" {...props} />
    </QueryClientProvider>,
  );
}

describe('PanelView', () => {
  it.each(FIXTURES.map((p) => [p.kind, p] as const))('renders a %s panel without throwing', async (_k, panel) => {
    const { container } = wrap(panel);
    if (panel.title) expect(screen.getByRole('region', { name: panel.title })).toBeInTheDocument();
    else expect(container.querySelector('section')).not.toBeNull();
    if (panel.kind === 'map') await screen.findByLabelText(/Map panel/);
  });

  it('describes a chart for screen readers and writes tone words next to the colour', () => {
    wrap(FIXTURES.find((p) => p.id === 'gauge') as PanelResult);
    expect(screen.getByRole('img', { name: /Gauge panel: 70/ })).toHaveAccessibleName(/Good/);
    expect(screen.getByText('Good', { selector: 'figcaption' })).toBeInTheDocument();
  });

  it('marks a coloured table cell with a hidden word and a visible symbol', () => {
    wrap(FIXTURES.find((p) => p.id === 'table') as PanelResult);
    expect(screen.getByText('(Bad)')).toBeInTheDocument();
    expect(screen.getByText('✕')).toBeInTheDocument();
  });

  it('shows the heat cells and writes retention as percent', () => {
    wrap(FIXTURES.find((p) => p.id === 'ret') as PanelResult);
    expect(screen.getByText('42.5%')).toBeInTheDocument();
    expect(screen.getByText('100%')).toBeInTheDocument();
  });

  it('shows a funnel with the share of the first step', () => {
    wrap(FIXTURES.find((p) => p.id === 'funnel') as PanelResult);
    expect(screen.getAllByText(/25% of the first step/).length).toBeGreaterThan(0);
  });

  it('says how many labels matched no region', async () => {
    wrap(FIXTURES.find((p) => p.id === 'map') as PanelResult);
    expect(await screen.findByText('2 labels did not match any region.')).toBeInTheDocument();
  });

  it('shows a visible stale badge with the time, and the data-as-of tooltip', () => {
    const p: PanelResult = { ...(FIXTURES[0] as PanelResult), freshness: { as_of: '2026-12-01T10:00:00Z', age_hours: 30, limit_hours: 24, stale: true, refresh_failed: false } };
    wrap(p);
    expect(screen.getByRole('status')).toHaveTextContent(/Stale data, as of/);
    expect(screen.getByRole('region', { name: 'KPI panel' })).toHaveAttribute('title', expect.stringContaining('Data as of'));
  });

  it('shows no badge for fresh data but keeps the tooltip', () => {
    const p: PanelResult = { ...(FIXTURES[0] as PanelResult), freshness: { as_of: '2026-12-01T10:00:00Z', age_hours: 1, limit_hours: 24, stale: false, refresh_failed: false } };
    wrap(p);
    expect(screen.queryByRole('status')).toBeNull();
    expect(screen.getByRole('region', { name: 'KPI panel' })).toHaveAttribute('title', expect.stringContaining('Data as of'));
  });

  it('flags a failed refresh', () => {
    const p: PanelResult = { ...(FIXTURES[0] as PanelResult), freshness: { as_of: '2026-12-01T10:00:00Z', age_hours: 1, limit_hours: null, stale: null, refresh_failed: true } };
    wrap(p);
    expect(screen.getByRole('status')).toHaveTextContent(/Refresh failed/);
  });

  it('shows a comment count on the panel', async () => {
    const onComments = vi.fn();
    wrap(FIXTURES[0] as PanelResult, { actions: { onComments }, commentCount: 3 });
    expect(screen.getByTestId('comment-badge')).toHaveTextContent('3');
    await userEvent.click(screen.getByRole('button', { name: /Comments on KPI panel \(3\)/ }));
    expect(onComments).toHaveBeenCalledWith('kpi');
  });

  describe('clicking a mark', () => {
    const click = { column: 'month', action: 'cross_filter' as const, drill: null };

    it('filters the other panels when the panel has a cross-filter click', async () => {
      const onCross = vi.fn();
      const panel: PanelResult = { ...(FIXTURES.find((p) => p.id === 'bar') as PanelResult), click };
      wrap(panel, { actions: { onCross } });
      await userEvent.click(screen.getByRole('button', { name: /^Feb: 20/ }));
      expect(onCross).toHaveBeenCalledWith(panel, click, 'Feb');
    });

    it('draws a picked mark as pressed and works from the keyboard', async () => {
      const onCross = vi.fn();
      const panel: PanelResult = { ...(FIXTURES.find((p) => p.id === 'bar') as PanelResult), click };
      wrap(panel, { actions: { onCross }, cross: { month: { values: ['Jan'], from: 'bar' } } });
      expect(screen.getByRole('button', { name: /^Jan: 10/ })).toHaveAttribute('aria-pressed', 'true');
      screen.getByRole('button', { name: /^Mar: 15/ }).focus();
      await userEvent.keyboard('{Enter}');
      expect(onCross).toHaveBeenCalledTimes(1);
    });

    it('does nothing on a panel without a click behaviour', () => {
      wrap(FIXTURES.find((p) => p.id === 'bar') as PanelResult, { actions: { onCross: vi.fn() } });
      expect(screen.queryAllByRole('button')).toHaveLength(0);
    });

    it('drills on a drill click', async () => {
      const onDrill = vi.fn();
      const drill = { column: 'month', action: 'drill' as const, drill: { to: 'rows' as const } };
      const panel: PanelResult = { ...(FIXTURES.find((p) => p.id === 'pie') as PanelResult), click: drill };
      wrap(panel, { actions: { onDrill } });
      await userEvent.click(screen.getByRole('button', { name: /Jan/ }));
      expect(onDrill).toHaveBeenCalledWith(panel, drill, 'Jan');
    });

    it('offers "Add note here" after a click on a line mark and anchors it to the mark', async () => {
      const actions: PanelActions = { onNote: vi.fn(), onCross: vi.fn() };
      const panel: PanelResult = { ...(FIXTURES.find((p) => p.id === 'line') as PanelResult), click };
      wrap(panel, { actions });
      await userEvent.click(screen.getByRole('button', { name: /^Mar: / }));
      // the click still filters; the note is offered right after
      expect(actions.onCross).toHaveBeenCalledWith(panel, click, 'Mar');
      expect(actions.onNote).not.toHaveBeenCalled();
      await userEvent.click(screen.getByRole('button', { name: 'Add note here' }));
      expect(actions.onNote).toHaveBeenCalledWith('line', 'Mar');
    });

    it('goes straight to the note on a panel without a click behaviour', async () => {
      const onNote = vi.fn();
      wrap(FIXTURES.find((p) => p.id === 'bar') as PanelResult, { actions: { onNote } });
      await userEvent.click(screen.getByRole('button', { name: /^Jan: 10/ }));
      expect(onNote).toHaveBeenCalledWith('bar', 'Jan');
    });

    it('offers no note on a pie or a table (no axis to pin it to)', () => {
      wrap(FIXTURES.find((p) => p.id === 'pie') as PanelResult, { actions: { onNote: vi.fn() } });
      expect(screen.queryAllByRole('button')).toHaveLength(0);
    });

    it('draws existing notes under the chart', () => {
      wrap(FIXTURES.find((p) => p.id === 'line') as PanelResult, { notes: [{ id: 'c1', x: 'Feb', body: 'Promo week' }] });
      expect(screen.getByLabelText('Notes on this panel')).toHaveTextContent('Feb: Promo week');
    });
  });
});
