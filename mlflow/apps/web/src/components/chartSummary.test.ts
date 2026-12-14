import { describe, expect, it } from 'vitest';
import { i18n } from '@/i18n';
import { plotlyTheme } from '@/hooks/usePlotlyTheme';
import { MAX_TABLE_ROWS, figureToTable, summarizeFigure, titleText, toArray } from './chartSummary';
import { themeFigureLayout } from './plotlyLayout';

const t = i18n.getFixedT('en', 'runs');

function b64(values: number[]): string {
  const bytes = new Uint8Array(new Float64Array(values).buffer);
  let bin = '';
  for (const b of bytes) bin += String.fromCharCode(b);
  return btoa(bin);
}

describe('chartSummary', () => {
  it('summarises a line chart with its range and last value', () => {
    const text = summarizeFigure(
      [{ type: 'scatter', name: 'CV score', x: [1, 2, 3], y: [0.5, 0.9, 0.7] }],
      { yaxis: { title: { text: 'Accuracy' } } },
      t,
      'Tuning history',
    );
    expect(text).toBe(
      'Tuning history: chart with 1 data series. CV score: 3 points, ranging from 0.5 to 0.9, last value 0.7.',
    );
  });

  it('names the highest and lowest bar of a horizontal bar chart', () => {
    const text = summarizeFigure(
      [{ type: 'bar', orientation: 'h', x: [0.8, 0.95, 0.6], y: ['lr', 'rf', 'knn'] }],
      { xaxis: { title: { text: 'AUC' } } },
      t,
      'Trials',
    );
    expect(text).toContain('AUC: 3 values; highest rf at 0.95, lowest knn at 0.6.');
  });

  it('skips decorative traces such as confidence bands', () => {
    const text = summarizeFigure(
      [
        { x: [1, 2], y: [1, 2], fill: 'toself', hoverinfo: 'skip' },
        { name: 'Score', x: [1, 2], y: [3, 4] },
      ],
      {},
      t,
      'Chart',
    );
    expect(text).toMatch(/^Chart: chart with 1 data series\. Score:/);
  });

  it('describes heatmaps as a grid and leaves them out of the table', () => {
    const data = [{ type: 'heatmap', name: 'Confusion', z: [[1, 2], [3, 4]] }];
    expect(summarizeFigure(data, {}, t, 'Matrix')).toContain(
      'Confusion: grid of 2 by 2 cells, values from 1 to 4.',
    );
    expect(figureToTable(data, {}, t)).toBeNull();
  });

  it('falls back to the layout title and reports an empty chart', () => {
    expect(summarizeFigure([], { title: { text: 'ROC <b>curve</b>' } }, t)).toBe(
      'ROC curve: chart with no data.',
    );
  });

  it('decodes plotly base64 typed arrays', () => {
    expect(toArray({ dtype: 'f8', bdata: b64([1.5, 2.5]) })).toEqual([1.5, 2.5]);
    expect(toArray({ dtype: 'f8', bdata: b64([1, 2, 3, 4]), shape: '2, 2' })).toEqual([
      [1, 2],
      [3, 4],
    ]);
    expect(toArray('nope')).toBeNull();
  });

  it('maps explicit tick text onto table labels', () => {
    const table = figureToTable(
      [{ x: [1, 2], y: [0.7, 0.8] }],
      { xaxis: { tickvals: [1, 2], ticktext: ['lr', 'rf'], title: { text: 'Trial' } }, yaxis: { title: 'F1' } },
      t,
    );
    expect(table).toEqual({ columns: ['Trial', 'F1'], rows: [['lr', '0.7'], ['rf', '0.8']], total: 2 });
  });

  it('adds a series column for multi-series charts and truncates long data', () => {
    const many = Array.from({ length: MAX_TABLE_ROWS + 5 }, (_, i) => i);
    const table = figureToTable(
      [
        { name: 'A', x: many, y: many },
        { name: 'B', x: [1], y: [2] },
      ],
      {},
      t,
    )!;
    expect(table.columns).toEqual(['Series', 'X', 'Value']);
    expect(table.rows).toHaveLength(MAX_TABLE_ROWS);
    expect(table.total).toBe(MAX_TABLE_ROWS + 6);
  });

  it('strips markup from titles', () => {
    expect(titleText('Line one<br>line <i>two</i>')).toBe('Line one line two');
  });
});

describe('themeFigureLayout', () => {
  it('leaves light mode untouched', () => {
    const layout = { title: { text: 'x' } };
    expect(themeFigureLayout(layout, plotlyTheme(false))).toBe(layout);
  });

  it('re-colours title, fonts, grid and background in dark mode', () => {
    const dark = plotlyTheme(true);
    const out = themeFigureLayout(
      { title: 'ROC', xaxis: { title: 'FPR' }, yaxis2: { gridcolor: '#fff' }, paper_bgcolor: '#fff' },
      dark,
    ) as Record<string, Record<string, unknown>>;
    expect(out.title).toEqual({ text: 'ROC', font: { color: dark.strongColor } });
    expect(out.paper_bgcolor).toBe('rgba(0,0,0,0)');
    expect(out.font).toEqual({ color: dark.fontColor });
    expect(out.xaxis!.gridcolor).toBe(dark.gridColor);
    expect(out.xaxis!.title).toEqual({ text: 'FPR', font: { color: dark.fontColor } });
    expect(out.yaxis2!.gridcolor).toBe(dark.gridColor);
  });
});
