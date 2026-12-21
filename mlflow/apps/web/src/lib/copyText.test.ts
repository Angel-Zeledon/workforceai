import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { copyText } from './copyText';

function clipboard(value: unknown) {
  Object.defineProperty(navigator, 'clipboard', { configurable: true, value });
}

afterEach(() => {
  clipboard(undefined);
  vi.restoreAllMocks();
});

describe('copyText', () => {
  it('uses the browser clipboard', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    clipboard({ writeText });
    expect(await copyText('abc')).toBe(true);
    expect(writeText).toHaveBeenCalledWith('abc');
  });

  it.each([
    ['over plain http, where there is no clipboard', undefined],
    ['when the browser denies it', { writeText: () => Promise.reject(new Error('denied')) }],
  ])('still copies %s', async (_name, value) => {
    clipboard(value);
    let copied = '';
    document.execCommand = vi.fn(() => {
      copied = (document.activeElement as HTMLTextAreaElement).value;
      return true;
    });
    const button = document.body.appendChild(document.createElement('button'));
    button.focus();
    expect(await copyText('secret-1')).toBe(true);
    expect(copied).toBe('secret-1');
    expect(document.querySelector('textarea')).toBeNull();
    expect(document.activeElement).toBe(button);
    button.remove();
  });

  it('says false when nothing could be copied', async () => {
    document.execCommand = vi.fn(() => false);
    expect(await copyText('x')).toBe(false);
  });

  it('is the only place that touches the clipboard', () => {
    const src = join(__dirname, '..');
    const files = (readdirSync(src, { recursive: true }) as string[]).filter(
      (f) => /\.tsx?$/.test(f) && !/\.test\.tsx?$/.test(f) && !f.endsWith('copyText.ts'),
    );
    expect(files.filter((f) => readFileSync(join(src, f), 'utf8').includes('clipboard?.writeText') ||
      readFileSync(join(src, f), 'utf8').includes('clipboard.writeText'))).toEqual([]);
  });
});
