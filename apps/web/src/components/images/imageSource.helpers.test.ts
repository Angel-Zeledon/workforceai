import { describe, expect, it } from 'vitest';
import type { ImageFeatures, ImageWarning } from '@/api/imageEndpoints';
import { currentStep, exampleList, minutesLeft, sortWarnings, warningSeverity } from './imageSource.helpers';

const f = (over: Partial<ImageFeatures>): ImageFeatures => ({
  status: 'running',
  job_id: 'j',
  done: 100,
  total: 700,
  ...over,
});

describe('currentStep', () => {
  it('follows the features state', () => {
    expect(currentStep({ features: null })).toBe('prepare');
    expect(currentStep({ features: f({ status: 'failed' }) })).toBe('prepare');
    expect(currentStep({ features: f({ status: 'queued' }) })).toBe('preparing');
    expect(currentStep({ features: f({ status: 'running' }) })).toBe('preparing');
    expect(currentStep({ features: f({ status: 'ready' }) })).toBe('train');
  });
});

describe('minutesLeft', () => {
  it('is derived from the real speed only', () => {
    expect(minutesLeft(f({ images_per_s: 5 }))).toBe(2); // 600 / 5 = 120 s
    expect(minutesLeft(f({ images_per_s: 1000 }))).toBe(1);
  });
  it('is null without a speed, when done or not running', () => {
    expect(minutesLeft(f({}))).toBeNull();
    expect(minutesLeft(f({ images_per_s: 0 }))).toBeNull();
    expect(minutesLeft(f({ images_per_s: 5, done: 700 }))).toBeNull();
    expect(minutesLeft(f({ images_per_s: 5, status: 'queued' }))).toBeNull();
    expect(minutesLeft(null)).toBeNull();
  });
});

describe('warnings', () => {
  const w = (code: string): ImageWarning => ({ code, count: 1, examples: ['a', 'b', 'c', 'd'] });
  it('puts what needs attention first', () => {
    const sorted = sortWarnings([w('duplicate_in_class'), w('class_imbalance'), w('unsupported_format')]);
    expect(sorted.map((x) => x.code)).toEqual(['class_imbalance', 'duplicate_in_class', 'unsupported_format']);
    expect(warningSeverity(w('too_few_per_class'))).toBe('attention');
    expect(warningSeverity(w('unsupported_format'))).toBe('info');
  });
  it('lists at most three examples', () => {
    expect(exampleList(w('x'))).toBe('a, b, c');
  });
});
