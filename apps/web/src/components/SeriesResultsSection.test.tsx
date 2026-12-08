import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { SeriesResults } from '@/api/types';
import { SeriesResultsSection } from './SeriesResultsSection';
import { seriesMetricColumns } from './SeriesResultsSection.helpers';

function results(n: number, over: Partial<SeriesResults> = {}): SeriesResults {
  return {
    column: 'sku',
    total: n + 5,
    trained: n,
    cap: n,
    capped: 5,
    too_short: 0,
    failed: [],
    intermittent: 1,
    rows: Array.from({ length: n }, (_, i) => ({
      series: `SKU-${i + 1}`,
      points: 120,
      total: 1000 - i,
      zero_share: i === 0 ? 0.7 : 0,
      metrics: { MASE: 0.8 + i / 100, MAE: 3.5, R2: 0.1 },
    })),
    ...over,
  };
}

describe('SeriesResultsSection', () => {
  it('shows each series, the cap and intermittent demand', () => {
    render(<SeriesResultsSection results={results(3)} />);
    expect(screen.getByText('Series (sku)')).toBeInTheDocument();
    expect(screen.getByText(/3 of 8 series trained\./)).toHaveTextContent(
      '5 series left out by the limit of 3 per run.',
    );
    expect(screen.getByText(/1 series has intermittent demand/)).toBeInTheDocument();
    expect(screen.getByText('SKU-1')).toBeInTheDocument();
    expect(screen.getByText('70%')).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'MASE' })).toBeInTheDocument();
    expect(screen.queryByRole('columnheader', { name: 'R2' })).toBeNull();
  });

  it('folds long tables', async () => {
    render(<SeriesResultsSection results={results(25)} />);
    expect(screen.getAllByRole('row')).toHaveLength(21);
    await userEvent.click(screen.getByRole('button', { name: 'Show all 25' }));
    expect(screen.getAllByRole('row')).toHaveLength(26);
  });

  it('picks MASE first, then the scale-dependent metrics present', () => {
    expect(seriesMetricColumns(results(1))).toEqual(['MASE', 'MAE']);
    expect(seriesMetricColumns(results(0))).toEqual([]);
  });
});
