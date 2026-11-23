import { describe, expect, it } from 'vitest';
import type { TFunction } from 'i18next';
import { i18n } from '@/i18n';
import { recommendationReasonText, recommendationRuleLabel } from './recommendationText';

const tIn = (lng: 'en' | 'es') => i18n.getFixedT(lng, 'runs') as unknown as TFunction<'runs'>;

const ID_REC = {
  rule: 'drop_id_like_columns',
  reasoning: 'dem_poll_avg_margin has a unique value per row (likely an ID column) — english',
  reason_code: 'drop_id_like_columns',
  reason_params: { columns: 'dem_poll_avg_margin', count: 1 },
};
const OHE_REC = {
  rule: 'one_hot_low_cardinality',
  reasoning: 'english',
  reason_code: 'one_hot_low_cardinality',
  reason_params: { items: [{ name: 'incumbent_party', unique: 2 }], max: 10 },
};

describe('recommendation text from codes', () => {
  it('localises reasons and rule labels to Spanish', async () => {
    await i18n.changeLanguage('es');
    const t = tIn('es');
    expect(recommendationReasonText(ID_REC, t)).toContain('dem_poll_avg_margin tiene un valor único por fila');
    expect(recommendationReasonText(OHE_REC, t)).toBe(
      'incumbent_party (2 categorías): baja cardinalidad (<= 10 categorías); se recomienda codificación One-Hot.',
    );
    expect(recommendationRuleLabel(ID_REC, t)).toBe('Eliminar columnas tipo ID');
    expect(recommendationRuleLabel(ID_REC, t)).not.toContain('drop_id_like_columns');
  });

  it('renders English from the same params and pluralises', async () => {
    await i18n.changeLanguage('en');
    const t = tIn('en');
    expect(recommendationReasonText(OHE_REC, t)).toContain('incumbent_party (2 categories)');
    expect(
      recommendationReasonText(
        { ...ID_REC, reason_params: { columns: 'a, b', count: 2 } },
        t,
      ),
    ).toContain('a, b have a unique value per row');
  });

  it('falls back to the server sentence without a code or for an unknown code', () => {
    const t = tIn('es');
    expect(recommendationReasonText({ reasoning: 'plain' }, t)).toBe('plain');
    expect(
      recommendationReasonText(
        { reasoning: 'server text', reason_code: 'brand_new', reason_params: { x: 1 } },
        t,
      ),
    ).toBe('server text');
    expect(recommendationRuleLabel({ rule: 'brand_new' }, t)).toBe('brand new');
  });
});
