import axios, { AxiosError } from 'axios';
import type { AxiosAdapter, InternalAxiosRequestConfig } from 'axios';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from './client';
import { useAuthStore } from '@/state/auth';

/** Fake server: refresh tokens rotate on use; reusing a revoked one is 401. */
function installFakeServer() {
  let valid = 'R1';
  let n = 1;
  const post = vi.spyOn(axios, 'post').mockImplementation(async (_url, body) => {
    const sent = (body as { refresh_token: string }).refresh_token;
    await new Promise((r) => setTimeout(r, 5));
    if (sent !== valid) {
      throw Object.assign(new Error('revoked'), { response: { status: 401 } });
    }
    n += 1;
    valid = `R${n}`;
    return {
      data: { access_token: `A${n}`, refresh_token: valid, token_type: 'bearer', expires_in: 3600 },
    };
  });
  const adapter: AxiosAdapter = async (config: InternalAxiosRequestConfig) => {
    const auth = String(config.headers.get('Authorization') ?? '');
    const ok = auth === 'Bearer A2';
    const response = { data: { ok }, status: ok ? 200 : 401, statusText: '', headers: {}, config };
    if (!ok) throw new AxiosError('unauthorized', 'ERR_BAD_REQUEST', config, null, response);
    return response;
  };
  api.defaults.adapter = adapter;
  return post;
}

describe('api client refresh', () => {
  beforeEach(() => {
    localStorage.clear();
    useAuthStore.setState({ accessToken: 'A1', refreshToken: 'R1', user: null });
  });
  afterEach(() => vi.restoreAllMocks());

  it('two concurrent 401s trigger exactly one refresh and both succeed', async () => {
    const post = installFakeServer();
    const [a, b] = await Promise.all([api.get('/x'), api.get('/y')]);
    expect(a.data.ok).toBe(true);
    expect(b.data.ok).toBe(true);
    expect(post).toHaveBeenCalledTimes(1);
    expect(useAuthStore.getState().refreshToken).toBe('R2');
  });

  it('bootstrap refresh concurrent with a 401 shares one refresh', async () => {
    const post = installFakeServer();
    useAuthStore.setState({ accessToken: null });
    const [ok, res] = await Promise.all([useAuthStore.getState().refresh(), api.get('/x')]);
    expect(ok).toBe(true);
    expect(res.data.ok).toBe(true);
    expect(post).toHaveBeenCalledTimes(1);
  });

  it('a genuine refresh failure clears the session', async () => {
    vi.spyOn(axios, 'post').mockRejectedValue(new Error('401'));
    expect(await useAuthStore.getState().refresh()).toBe(false);
    expect(useAuthStore.getState().refreshToken).toBeNull();
    expect(localStorage.getItem('pycaret.refresh_token')).toBeNull();
  });
});
