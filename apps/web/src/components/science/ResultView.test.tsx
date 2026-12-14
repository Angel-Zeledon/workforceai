import { describe, expect, it } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import type { ScienceResult } from '@/api/science';
import { ResultView, tableToCsv } from './ResultView';

const MATHML = '<math><mfrac><mi>a</mi><mn>2</mn></mfrac><script>alert(1)</script></math>';
const SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><script>alert(1)</script><circle cx="5" cy="5" r="3" onclick="x()"/></svg>';

const RESULT: ScienceResult = {
  warnings: [{ en: 'Small sample', es: 'Muestra pequeña' }, 'plain warning'],
  metrics: { p_value: 0.0123 },
  blocks: [
    { type: 'table', title: 'Means', columns: ['group', { en: 'mean', es: 'media' }], rows: [['a', 1.5], ['b', 2.25]], note: 'two groups', truncated: true },
    { type: 'scalars', title: 'Stats', items: [{ label: 't', value: 2.5, unit: 'sigma' }] },
    { type: 'plot', title: 'Curve', series: [{ name: 'f', kind: 'line', x: [1, 2, 3], y: [1, 4, 9] }, { name: 'band', kind: 'band', x: [1, 2, 3], y: [1, 4, 9], y_lo: [0, 3, 8], y_hi: [2, 5, 10] }, { name: 'pts', kind: 'scatter', x: [1, 2], y: [2, 3] }], x_label: 'x', y_label: 'y' },
    { type: 'plot', title: 'Log', series: [{ name: 'g', kind: 'bar', x: [1, 10, 100], y: [1, 10, 100] }], x_log: true, y_log: true },
    { type: 'heatmap', title: 'Grid', z: [[1, 2], [3, 4]], x: [0, 1], y: [0, 1] },
    { type: 'equation', label: 'Fit', latex: 'a/2', mathml: MATHML },
    { type: 'equation', label: 'Broken', latex: 'x^2', mathml: '<p>nope</p>' },
    { type: 'text', text: { en: 'Hello', es: 'Hola' } },
    { type: 'molecule', smiles: 'CCO', svg: SVG, label: 'Ethanol' },
  ],
};

describe('ResultView', () => {
  it('renders every block type', () => {
    const { container } = render(<ResultView result={RESULT} />);
    const table = screen.getByTestId('block-table');
    expect(within(table).getByText('Means')).toBeInTheDocument();
    expect(within(table).getByText('mean')).toBeInTheDocument();
    expect(within(table).getByText('2.25')).toBeInTheDocument();
    expect(within(table).getByText('two groups')).toBeInTheDocument();
    expect(within(table).getByText(/first 2 rows/)).toBeInTheDocument();
    expect(within(table).getByRole('button', { name: 'Copy as CSV' })).toBeInTheDocument();
    expect(screen.getByTestId('block-scalars')).toHaveTextContent('2.5');
    expect(screen.getAllByTestId('science-plot')).toHaveLength(2);
    expect(screen.getByTestId('science-heatmap')).toBeInTheDocument();
    expect(screen.getByTestId('heatmap-legend')).toBeInTheDocument();
    expect(screen.getByTestId('block-text')).toHaveTextContent('Hello');
    expect(screen.getByTestId('block-metrics')).toHaveTextContent('p_value');
    expect(container.querySelectorAll('svg circle').length).toBeGreaterThan(0);
  });

  it('shows warnings and sanitises equations and molecules', () => {
    const { container } = render(<ResultView result={RESULT} />);
    expect(screen.getByText('Small sample')).toBeInTheDocument();
    expect(screen.getByText('plain warning')).toBeInTheDocument();
    const eq = screen.getByTestId('equation-mathml');
    expect(eq.innerHTML).toContain('mfrac');
    expect(eq.innerHTML).not.toContain('script');
    // Unusable MathML falls back to the LaTeX source.
    expect(screen.getByTestId('equation-latex')).toHaveTextContent('x^2');
    expect(container.innerHTML).not.toContain('alert(1)');
    expect(container.innerHTML).not.toContain('onclick');
    expect(screen.getByTestId('block-molecule')).toHaveTextContent('CCO');
  });

  it('builds CSV with quoting', () => {
    expect(tableToCsv({ type: 'table', columns: ['a', 'b'], rows: [['x,y', 1], ['q"', null]] }, 'en')).toBe('a,b\n"x,y",1\n"q""",');
  });
});
