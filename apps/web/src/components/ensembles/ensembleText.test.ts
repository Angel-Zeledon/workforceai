import { afterEach, describe, expect, it } from 'vitest';
import { i18n } from '@/i18n';
import {
  blendMethodText,
  ensembleErrorMessage,
  ensembleReasonText,
  ensembleTrialName,
} from './ensembleText';

const tr = () => i18n.getFixedT(null, 'runs') as never;

afterEach(async () => {
  await i18n.changeLanguage('en');
});

describe('ensemble text', () => {
  it('localizes reason codes and keeps the server text for unknown codes', async () => {
    await i18n.changeLanguage('es');
    expect(ensembleReasonText(tr(), 'ensemble_trial_baseline', {}, 'Baseline reference models')).toMatch(
      /referencia/,
    );
    expect(ensembleReasonText(tr(), 'ensemble_task_unsupported', { task: 'time_series' }, 'x')).toContain(
      'ejecuciones de pronóstico',
    );
    expect(ensembleReasonText(tr(), 'ensemble_task_unsupported', { task: 'anomaly' }, 'x')).toContain(
      'detección de anomalías',
    );
    expect(ensembleReasonText(tr(), 'ensemble_from_the_future', {}, 'Server English')).toBe(
      'Server English',
    );
    expect(ensembleReasonText(tr(), null, {}, 'Plain')).toBe('Plain');
  });

  it('composes the member reason for an ineligible model', async () => {
    await i18n.changeLanguage('es');
    const text = ensembleReasonText(
      tr(),
      'ensemble_member_ineligible',
      { model: 'Random Forest', member_code: 'ensemble_trial_nested' },
      '',
    );
    expect(text).toBe('Random Forest: Un ensamble no puede anidarse dentro de otro.');
  });

  it('maps blend method ids to localized labels', async () => {
    await i18n.changeLanguage('es');
    const m = blendMethodText(tr(), { id: 'soft', label: 'Soft voting', description: 'Averages' });
    expect(m.label).toBe('Votación suave');
    expect(blendMethodText(tr(), { id: 'new', label: 'New', description: 'D' }).label).toBe('New');
  });

  it('turns a coded 422 into the specific localized reason', async () => {
    await i18n.changeLanguage('es');
    const err = {
      response: {
        status: 422,
        data: {
          detail: 'Select at least 2 different models to combine.',
          code: 'ensemble_request_invalid',
          params: { reason_code: 'ensemble_too_few_models', min: 2 },
        },
      },
    };
    expect(ensembleErrorMessage(tr(), err)).toBe('Selecciona al menos 2 modelos distintos para combinar.');
  });

  it('composes blend / stack names client-side, null for old rows', async () => {
    const meta = (id: string) => (id === 'rf' ? 'Random Forest' : id);
    const stacked = {
      kind: 'stacked' as const,
      parent_trial_ids: ['a', 'b', 'c'],
      params: { _ensemble: { kind: 'stack', meta_learner: 'rf', member_trial_ids: ['a', 'b', 'c'] } },
    };
    await i18n.changeLanguage('es');
    expect(ensembleTrialName(tr(), stacked, meta)).toBe(
      'Apilamiento (3 modelos, metamodelo: Random Forest)',
    );
    const blended = {
      kind: 'blended' as const,
      parent_trial_ids: ['a', 'b'],
      params: { _ensemble: { kind: 'blend', method: 'hard', member_trial_ids: ['a', 'b'] } },
    };
    expect(ensembleTrialName(tr(), blended, meta)).toBe('Combinación (2 modelos, votación dura)');
    await i18n.changeLanguage('en');
    expect(ensembleTrialName(tr(), blended, meta)).toBe('Blend (2 models, hard voting)');
    expect(ensembleTrialName(tr(), { kind: 'blended', parent_trial_ids: [], params: {} }, meta)).toBeNull();
    expect(ensembleTrialName(tr(), { kind: 'compare', parent_trial_ids: [], params: {} }, meta)).toBeNull();
  });
});
