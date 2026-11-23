import { describe, expect, it } from 'vitest';
import type { TFunction } from 'i18next';
import { i18n } from '@/i18n';
import {
  leakageMeasureText,
  qualityDetailText,
  suggestionReasonText,
  warningKindLabel,
  warningText,
} from './dataQuality.helpers';

const tIn = (lng: 'en' | 'es') => i18n.getFixedT(lng, 'data') as unknown as TFunction<'data'>;

describe('server sentences from codes', () => {
  it('renders a warning from its params in the reader language', async () => {
    await i18n.changeLanguage('es');
    const w = {
      kind: 'high_correlation',
      message: 'english from server',
      params: { a: 'x', b: 'y', r: 0.9731, threshold: 0.95 },
    };
    expect(warningText(w, tIn('es'))).toContain('x y y tienen r de Pearson');
    expect(warningText(w, tIn('es'))).toContain('0.973');
    await i18n.changeLanguage('en');
    expect(warningText(w, tIn('en'))).toContain('x and y have Pearson r=0.973');
  });

  it('picks the leakage verdict and localises the statistic', () => {
    const w = {
      kind: 'possible_leakage',
      message: 'm',
      params: { strength: 0.99, measure_code: 'nmi', target: 'y', rows: 200, verdict: 'certain' },
    };
    const es = warningText(w, tIn('es'));
    expect(es).toContain('información mutua normalizada');
    expect(es).toContain('casi con seguridad');
  });

  it('pluralises duplicate rows', () => {
    const one = { kind: 'duplicates', message: 'm', params: { count: 1 } };
    const many = { kind: 'duplicates', message: 'm', params: { count: 3 } };
    expect(warningText(one, tIn('es'))).toBe('1 fila duplicada.');
    expect(warningText(many, tIn('es'))).toBe('3 filas duplicadas.');
  });

  it('falls back to the server text without params or without a string', () => {
    expect(warningText({ kind: 'missing', message: 'server text' }, tIn('es'))).toBe('server text');
    expect(warningText({ kind: 'brand_new', message: 'server text', params: {} }, tIn('es'))).toBe(
      'server text',
    );
  });

  it('labels the three kinds that used to render as raw English', () => {
    for (const kind of ['duplicate_columns', 'high_correlation', 'outliers']) {
      expect(warningKindLabel(kind, tIn('es'))).not.toBe(kind.replace(/_/g, ' '));
    }
    expect(warningKindLabel('high_correlation', tIn('es'))).toBe('correlación alta');
  });

  it('renders quality details, reasons and measures', async () => {
    await i18n.changeLanguage('es');
    const t = tIn('es');
    expect(
      qualityDetailText({ name: 'missing', detail: 'x', params: { pct: 12.5, floor: 20 } }, t),
    ).toBe('12.5% de las celdas están vacías (penalización completa al 20%).');
    expect(qualityDetailText({ name: 'leakage', detail: 'x', params: { count: 0 } }, t)).toContain(
      'Ninguna columna',
    );
    expect(
      suggestionReasonText(
        { reason: 'x', reason_code: 'label_binary', params: { target: 'y', dtype: 'object', unique: 2, rows: 30 } },
        t,
      ),
    ).toContain('clasificación binaria');
    expect(suggestionReasonText({ reason: 'plain' }, t)).toBe('plain');
    expect(leakageMeasureText({ measure: '|Pearson r|', measure_code: 'pearson' }, t)).toBe(
      '|r de Pearson|',
    );
  });
});
