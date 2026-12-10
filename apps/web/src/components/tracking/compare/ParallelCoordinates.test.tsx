import { describe, expect, it } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { PC_H, ParallelCoordinates, runPath } from './ParallelCoordinates';

const runs = [
  { id: 'a', label: 'run a', color: '#111111' },
  { id: 'b', label: 'run b', color: '#222222' },
  { id: 'c', label: 'run c', color: '#333333' },
];

describe('runPath', () => {
  it('moves to the first point, lines to the rest, and breaks at a missing value', () => {
    expect(runPath([0, 1, 0.5], [10, 20, 30])).toMatch(/^M10\.0,\d+\.\d L20\.0,\d+\.\d L30\.0,\d+\.\d$/);
    const broken = runPath([0, null, 1], [10, 20, 30]);
    expect(broken.match(/M/g)).toHaveLength(2);
    expect(broken).not.toContain('L');
  });

  it('puts 1 at the top of the plot and 0 at the bottom', () => {
    const top = Number(/,(\d+\.\d)/.exec(runPath([1], [0]))![1]);
    const bottom = Number(/,(\d+\.\d)/.exec(runPath([0], [0]))![1]);
    expect(top).toBeLessThan(bottom);
    expect(bottom).toBeLessThan(PC_H);
  });
});

describe('<ParallelCoordinates>', () => {
  const axes = [
    { id: 'params.lr', label: 'lr', values: [0.1, 0.2, 0.3] },
    { id: 'params.act', label: 'act', values: ['relu', 'tanh', 'relu'] },
    { id: 'metrics.acc', label: 'acc', values: [0.8, null, 0.9] },
  ];

  it('draws one path per run and one axis per column', () => {
    render(<ParallelCoordinates title="Compare" runs={runs} axes={axes} />);
    const svg = screen.getByTestId('parallel-svg');
    expect(svg.querySelectorAll('path[data-run-id]')).toHaveLength(3);
    expect(svg.querySelectorAll('[data-axis]')).toHaveLength(3);
  });

  it('spaces a categorical axis evenly and keeps runs with the same value level', () => {
    render(<ParallelCoordinates title="Compare" runs={runs} axes={axes.slice(0, 2)} />);
    const ys = runs.map((r) => {
      const d = document.querySelector(`path[data-run-id="${r.id}"]`)!.getAttribute('d')!;
      return d.split(/[ML]/).filter(Boolean).map((p) => Number(p.trim().split(',')[1]));
    });
    // categories sorted: relu (bottom), tanh (top)
    expect(ys[0]![1]).toBe(ys[2]![1]);
    expect(ys[1]![1]).toBeLessThan(ys[0]![1]!);
  });

  it('breaks the line of a run with a missing value instead of inventing one', () => {
    render(<ParallelCoordinates title="Compare" runs={runs} axes={axes} />);
    const d = document.querySelector('path[data-run-id="b"]')!.getAttribute('d')!;
    expect(d.match(/M/g)).toHaveLength(1);
    expect(d.match(/L/g)).toHaveLength(1);
  });

  it('dims the other runs while one is hovered', async () => {
    render(<ParallelCoordinates title="Compare" runs={runs} axes={axes} />);
    fireEvent.mouseEnter(document.querySelector('path[data-run-id="a"]')!);
    expect(document.querySelector('path[data-run-id="b"]')).toHaveAttribute('stroke-opacity', '0.12');
    expect(document.querySelector('path[data-run-id="a"]')).toHaveAttribute('stroke-opacity', '0.9');
    fireEvent.mouseLeave(document.querySelector('path[data-run-id="a"]')!);
    expect(document.querySelector('path[data-run-id="b"]')).toHaveAttribute('stroke-opacity', '0.9');
  });

  it('has a text alternative: an accessible name and the same numbers as a table', async () => {
    render(<ParallelCoordinates title="Compare" runs={runs} axes={axes} />);
    expect(screen.getByRole('img', { name: 'Compare: 3 runs across 3 axes' })).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'View as table' }));
    expect(screen.getByRole('table')).toHaveTextContent('relu');
  });

  it('asks for at least two axes', () => {
    render(<ParallelCoordinates title="Compare" runs={runs} axes={axes.slice(0, 1)} />);
    expect(screen.getByText(/at least two/)).toBeInTheDocument();
  });
});
