import { describe, expect, it } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import { PivotChart } from './PivotChart';
import type { ChartData } from './pivotChart';

const data = (over: Partial<ChartData> = {}): ChartData => ({
  x: ['north', 'south', 'east'],
  xKind: 'category',
  series: [
    { name: 'Units', values: [30, 12, 20] },
    { name: 'Orders', values: [3, 1, null] },
  ],
  ...over,
});

describe('<PivotChart>', () => {
  it('describes the chart for assistive technology and lists the legend', () => {
    render(<PivotChart data={data()} type="bar" title="By region" />);
    const fig = screen.getByRole('img');
    expect(fig).toHaveAccessibleName(/By region: Bars chart, 3 points, series Units, Orders/);
    const legend = screen.getByRole('list', { name: 'Series' });
    expect(within(legend).getAllByRole('listitem')).toHaveLength(2);
    expect(fig.querySelectorAll('rect').length).toBe(5);
  });

  it.each(['line', 'area', 'stacked_bar'] as const)('draws %s', (type) => {
    render(<PivotChart data={data()} type={type} />);
    expect(screen.getByRole('img')).toHaveAccessibleName(new RegExp(String(type === 'stacked_bar' ? 'Stacked bars' : type === 'line' ? 'Lines' : 'Area')));
  });

  it('says when series or points were cut', () => {
    render(<PivotChart data={data({ truncatedSeries: true, x: Array.from({ length: 70 }, (_, i) => `p${i}`), series: [{ name: 'S', values: Array(70).fill(1) }] })} type="bar" />);
    expect(screen.getByTestId('chart-truncated')).toHaveTextContent(/Only the first series/);
    expect(screen.getByTestId('chart-truncated')).toHaveTextContent(/first 60 points; 10 more/);
  });

  it('draws a funnel with the conversion percentages', () => {
    render(<PivotChart data={{ x: ['visit', 'cart'], xKind: 'category', series: [{ name: 'entities', values: [200, 50] }] }} type="funnel" />);
    expect(screen.getByRole('img')).toHaveAccessibleName(/funnel with the steps visit 200 \(100%\), cart 50 \(25%\)/);
    expect(screen.getByText(/25% of the first step/)).toBeInTheDocument();
    expect(screen.getByText(/25% of the previous step/)).toBeInTheDocument();
  });

  it('shows a plain note when there is nothing to draw', () => {
    render(<PivotChart data={{ x: [], xKind: 'category', series: [] }} type="bar" />);
    expect(screen.getByText('There is nothing to draw for this result.')).toBeInTheDocument();
  });
});
