import { describe, expect, it } from 'vitest';
import { nextFreeSlug, normalizeSlugInput, slugProblem } from './slug.helpers';

describe('slug helpers', () => {
  it('names what is wrong', () => {
    expect(slugProblem('')).toBeNull();
    expect(slugProblem('iris-prod')).toBeNull();
    expect(slugProblem('ab')).toBe('short');
    expect(slugProblem('-iris')).toBe('edge');
    expect(slugProblem('iris-')).toBe('edge');
    expect(slugProblem('Iris')).toBe('chars');
    expect(slugProblem('iris$')).toBe('chars');
    expect(slugProblem('a'.repeat(65))).toBe('long');
  });

  it('turns spaces, dots and underscores into dashes', () => {
    expect(normalizeSlugInput('My Model_v1.2')).toBe('my-model-v1-2');
  });

  it('suggests the next free name within the length limit', () => {
    expect(nextFreeSlug('iris')).toBe('iris-2');
    expect(nextFreeSlug('iris-2')).toBe('iris-3');
    const long = nextFreeSlug('a'.repeat(64));
    expect(long.length).toBeLessThanOrEqual(64);
    expect(long.endsWith('-2')).toBe(true);
  });
});
