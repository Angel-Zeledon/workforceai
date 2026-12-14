import { describe, expect, it } from 'vitest';
import type { MonitorConfig, MonitorWindow } from '@/api/modelMonitor';
import { familySeries, toBody } from './modelMonitor.helpers';

const win = (metrics: Record<string, number>) => ({ metrics }) as unknown as MonitorWindow;

describe('text and embedding drift', () => {
  it('plots the text and embedding metrics a window carries', () => {
    const w = [win({ text_length_psi: 0.1, text_oov_rate: 0.02, embedding_mmd: 0.3 })];
    expect(familySeries('text_drift', null, w, [])).toEqual(['text_length_psi', 'text_oov_rate']);
    expect(familySeries('embedding_drift', null, w, [])).toEqual(['embedding_mmd']);
  });

  it('always sends the watched columns, empty when unset', () => {
    const body = toBody({ enabled: true, granularity: 'day', lookback_windows: 30, baseline: { kind: 'training' }, label_delay_hours: 0, min_labelled: 30, min_rows: 100, segments: [], custom_metrics: [], rules: [], explain_sample_rate: 0, explain_max_per_day: 200 } as MonitorConfig);
    expect(body.text_columns).toEqual([]);
    expect(body.embedding_columns).toEqual([]);
  });
});
