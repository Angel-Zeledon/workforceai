import { describe, expect, it } from 'vitest';
import { parseVars } from './PlaygroundTab';

describe('parseVars', () => {
  it('reads name=value lines and keeps equals signs in values', () => {
    expect(parseVars('a=1\n b = x=y \nnoequals\n=bad')).toEqual({ a: '1', b: 'x=y' });
  });
});
