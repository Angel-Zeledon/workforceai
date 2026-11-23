import type { AxiosAdapter, InternalAxiosRequestConfig } from 'axios';
import { afterEach, describe, expect, it } from 'vitest';
import { api } from './client';
import { setLanguage } from '@/i18n';

const originalAdapter = api.defaults.adapter;

function captureHeaders(): { sent: () => string | undefined } {
  let seen: string | undefined;
  const adapter: AxiosAdapter = async (config: InternalAxiosRequestConfig) => {
    seen = String(config.headers.get('Accept-Language') ?? '');
    return { data: {}, status: 200, statusText: '', headers: {}, config };
  };
  api.defaults.adapter = adapter;
  return { sent: () => seen };
}

describe('api client language', () => {
  afterEach(async () => {
    api.defaults.adapter = originalAdapter;
    await setLanguage('en');
  });

  it('sends the UI language as Accept-Language and follows a switch', async () => {
    const cap = captureHeaders();
    await setLanguage('es');
    await api.get('/anything');
    expect(cap.sent()).toBe('es');
    await setLanguage('en');
    await api.get('/anything');
    expect(cap.sent()).toBe('en');
  });
});
