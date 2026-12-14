import { describe, expect, it } from 'vitest';
import { localizeLayout } from './plotText';

const t = (k: string, o?: Record<string, unknown>) =>
  ({ 'plotText.anomalyScore': 'Puntaje', 'plotText.count': 'Cantidad', 'plotText.threshold': `umbral = ${o?.value}` })[k] ?? k;

describe('localizeLayout', () => {
  it('translates axis titles and the threshold label, keeps unknown text', () => {
    const out = localizeLayout(
      {
        xaxis: { title: { text: 'Anomaly score' } },
        yaxis: { title: 'Count' },
        annotations: [{ text: 'threshold = 0.000' }, { text: 'other' }],
      },
      t,
    ) as { xaxis: { title: { text: string } }; yaxis: { title: string }; annotations: { text: string }[] };
    expect(out.xaxis.title.text).toBe('Puntaje');
    expect(out.yaxis.title).toBe('Cantidad');
    expect(out.annotations.map((a) => a.text)).toEqual(['umbral = 0.000', 'other']);
  });
});
