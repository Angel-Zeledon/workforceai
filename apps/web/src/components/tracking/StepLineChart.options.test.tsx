import { describe, expect, it } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { StepLineChart } from './StepLineChart';

const line = [
  { step: 0, value: 1 },
  { step: 1, value: 0.1 },
  { step: 2, value: 0.01 },
];

const paths = (c: HTMLElement) => c.querySelectorAll('svg[role="img"] path');

describe('StepLineChart options', () => {
  it('defaults are unchanged: one path, no smoothing trace', () => {
    const { container } = render(<StepLineChart title="loss" series={[{ label: 'a', points: line }]} />);
    expect(paths(container)).toHaveLength(1);
  });

  it('smoothing adds the raw trace and reads the smoothed value', () => {
    const { container } = render(<StepLineChart title="loss" series={[{ label: 'a', points: line }]} smoothing={0.5} />);
    expect(paths(container)).toHaveLength(2);
    fireEvent.focus(screen.getByRole('img'));
    expect(screen.getByTestId('chart-readout')).not.toHaveTextContent('0.01');
  });

  it('log scale labels the axis with powers of ten and skips non-positive values', () => {
    const { container } = render(
      <StepLineChart title="loss" series={[{ label: 'a', points: [...line, { step: 3, value: 0 }] }]} logY />,
    );
    expect(screen.getAllByText('0.1').length).toBeGreaterThan(0);
    expect(paths(container)[0]!.getAttribute('d')).not.toContain('NaN');
    expect(paths(container)[0]!.getAttribute('d')!.split('L')).toHaveLength(3);
  });

  it('says so when a log axis has nothing to draw', () => {
    render(<StepLineChart title="loss" series={[{ label: 'a', points: [{ step: 0, value: 0 }, { step: 1, value: -1 }] }]} logY />);
    expect(screen.getByText(/No positive values/)).toBeInTheDocument();
  });

  it('elapsed time ticks and readout', () => {
    render(
      <StepLineChart
        title="loss"
        xMode="relative"
        series={[{ label: 'a', points: [{ step: 0, value: 1 }, { step: 100, value: 2 }] }]}
      />,
    );
    expect(screen.getAllByText('1m 40s').length).toBeGreaterThan(0);
    fireEvent.focus(screen.getByRole('img'));
    expect(screen.getByTestId('chart-readout')).toHaveTextContent('1m 40s');
  });
});
