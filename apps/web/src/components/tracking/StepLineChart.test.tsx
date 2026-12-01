import { describe, expect, it } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { extentOf, niceTicks, pathOf } from './chartMath';
import { StepLineChart } from './StepLineChart';

describe('chart helpers', () => {
  it('picks round ticks inside the range', () => {
    expect(niceTicks(0, 1, 4)).toEqual([0, 0.25, 0.5, 0.75, 1]);
    expect(niceTicks(0, 100, 4)).toEqual([0, 25, 50, 75, 100]);
    expect(niceTicks(3, 3)).toEqual([3]);
    expect(niceTicks(Number.NaN, 3)).toEqual([]);
  });

  it('finds the extent of several series and pads a flat one', () => {
    const e = extentOf([
      { label: 'a', points: [{ step: 0, value: 1 }, { step: 4, value: 3 }] },
      { label: 'b', points: [{ step: 2, value: -1 }] },
    ]);
    expect(e).toEqual({ xMin: 0, xMax: 4, yMin: -1, yMax: 3 });
    const flat = extentOf([{ label: 'a', points: [{ step: 5, value: 2 }] }])!;
    expect(flat.xMax).toBeGreaterThan(flat.xMin);
    expect(flat.yMax).toBeGreaterThan(flat.yMin);
    expect(extentOf([{ label: 'a', points: [] }])).toBeNull();
  });

  it('draws a path from the first to the last point', () => {
    const e = { xMin: 0, xMax: 10, yMin: 0, yMax: 1 };
    const d = pathOf([{ step: 0, value: 0 }, { step: 10, value: 1 }], e);
    expect(d.startsWith('M')).toBe(true);
    expect(d.split('L')).toHaveLength(2);
  });
});

describe('StepLineChart', () => {
  const series = [
    { label: 'baseline', points: [{ step: 0, value: 1 }, { step: 1, value: 0.5 }, { step: 2, value: 0.25 }] },
    { label: 'wider', points: [{ step: 0, value: 0.9 }, { step: 1, value: 0.4 }, { step: 2, value: 0.1 }] },
  ];

  it('overlays every series with a legend and one path each', () => {
    const { container } = render(<StepLineChart title="loss" series={series} />);
    expect(screen.getByText('loss')).toBeInTheDocument();
    expect(screen.getByText('baseline')).toBeInTheDocument();
    expect(screen.getByText('wider')).toBeInTheDocument();
    expect(container.querySelectorAll('path')).toHaveLength(2);
    expect(screen.getByRole('img')).toHaveAccessibleName('loss over steps, 3 points');
  });

  it('reads the values of every run at the hovered step (keyboard too)', () => {
    render(<StepLineChart title="loss" series={series} />);
    const chart = screen.getByRole('img');
    fireEvent.focus(chart);
    expect(screen.getByTestId('chart-readout')).toHaveTextContent('Step 2');
    expect(screen.getByTestId('chart-readout')).toHaveTextContent('baseline: 0.25');
    fireEvent.keyDown(chart, { key: 'ArrowLeft' });
    expect(screen.getByTestId('chart-readout')).toHaveTextContent('Step 1');
    expect(screen.getByTestId('chart-readout')).toHaveTextContent('wider: 0.4');
    fireEvent.blur(chart);
    expect(screen.queryByTestId('chart-readout')).not.toBeInTheDocument();
  });

  it('renders nothing without points', () => {
    const { container } = render(<StepLineChart title="x" series={[{ label: 'a', points: [] }]} />);
    expect(container).toBeEmptyDOMElement();
  });
});
