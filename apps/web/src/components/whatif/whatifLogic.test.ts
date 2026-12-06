import { describe, expect, it } from 'vitest';
import { i18n } from '@/i18n';
import type { WhatIfFeature, WhatIfMeta } from '@/api/whatif';
import { defaultWantedClass, pickText, sameRow, show, sliderStep, typicalRow } from './whatifLogic';

const META: WhatIfMeta = {
  task: 'classification',
  target: 'y',
  classes: ['no', 'yes'],
  target_info: {},
  features: [
    { name: 'income', kind: 'number', blocked: null, changeable: true, typical: 50, min: 0, max: 100 },
    { name: 'region', kind: 'choice', blocked: null, changeable: true, typical: 'north', choices: ['north', 'south'] },
  ],
  samples: [],
  limits: { max_change_features: 3, reasons: 5, points: 40 },
};

describe('whatif logic', () => {
  it('starts from the typical value of every feature', () => {
    expect(typicalRow(META)).toEqual({ income: 50, region: 'north' });
  });

  it('picks a slider step that gives about 200 positions', () => {
    const f = (o: Partial<WhatIfFeature>): WhatIfFeature => ({ name: 'x', kind: 'number', blocked: null, changeable: true, ...o });
    expect(sliderStep(f({ integer: true, min: 0, max: 10 }))).toBe(1);
    expect(sliderStep(f({ min: 0, max: 100 }))).toBe(0.5);
    expect(sliderStep(f({ min: 0, max: 1 }))).toBe(0.005);
    expect(sliderStep(f({ min: 3, max: 3 }))).toBe(0.01);
  });

  it('compares rows by value', () => {
    expect(sameRow({ a: 1, b: 'x' }, { a: 1, b: 'x' })).toBe(true);
    expect(sameRow({ a: 1 }, { a: 2 })).toBe(false);
  });

  it('wants the other class by default', () => {
    expect(defaultWantedClass(META, 'no')).toBe('yes');
    expect(defaultWantedClass(META, 'yes')).toBe('no');
  });

  it('shows short numbers and empty values', () => {
    expect(show(3.14159265)).toBe('3.142');
    expect(show(null)).toBe('');
    expect(show(7)).toBe('7');
  });

  it('shows the server sentence in the interface language', async () => {
    const text = { en: 'Change a.', es: 'Cambia a.' };
    expect(pickText(text)).toBe('Change a.');
    await i18n.changeLanguage('es');
    expect(pickText(text)).toBe('Cambia a.');
    await i18n.changeLanguage('en');
  });
});
