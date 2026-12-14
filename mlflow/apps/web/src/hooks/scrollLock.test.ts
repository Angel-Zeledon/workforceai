import { afterEach, describe, expect, it } from 'vitest';
import { lockPageScroll } from '@/hooks/scrollLock';

describe('lockPageScroll', () => {
  afterEach(() => {
    document.body.style.overflow = '';
  });

  it('keeps the page locked until the last lock is released, in any order', () => {
    const a = lockPageScroll();
    const b = lockPageScroll();
    expect(document.body.style.overflow).toBe('hidden');
    a();
    expect(document.body.style.overflow).toBe('hidden');
    b();
    expect(document.body.style.overflow).toBe('');
  });

  it('restores the original value and ignores a double release', () => {
    document.body.style.overflow = 'scroll';
    const a = lockPageScroll();
    a();
    a();
    expect(document.body.style.overflow).toBe('scroll');
  });
});
