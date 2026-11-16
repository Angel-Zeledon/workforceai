import { describe, expect, it } from 'vitest';
import { returnPath } from './sessionRouting';

describe('returnPath', () => {
  it('keeps path, query and hash of an in-app page', () => {
    expect(returnPath({ from: '/runs/r1/results?tab=trials#best' })).toBe(
      '/runs/r1/results?tab=trials#best',
    );
  });

  it('accepts a Location-shaped object', () => {
    expect(returnPath({ from: { pathname: '/account', search: '?a=1', hash: '#x' } })).toBe(
      '/account?a=1#x',
    );
  });

  it.each([
    ['no state', null],
    ['no from', {}],
    ['a number', { from: 42 }],
    ['an absolute URL', { from: 'https://evil.example/' }],
    ['a protocol-relative URL', { from: '//evil.example/x' }],
    ['a backslash trick', { from: '/\\evil.example' }],
    ['a guest page', { from: '/login?x=1' }],
    ['setup', { from: '/setup' }],
  ])('rejects %s', (_label, state) => {
    expect(returnPath(state)).toBeNull();
  });
});
