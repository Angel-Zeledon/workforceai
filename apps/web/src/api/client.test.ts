import axios, { AxiosError } from 'axios';
import type { AxiosAdapter, InternalAxiosRequestConfig } from 'axios';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { api, errorMessage } from './client';
import type { TokenPair } from './types';
import { useAuthStore } from '@/state/auth';

/** Fake server: refresh tokens rotate on use; reusing a revoked one is 401. */
function installFakeServer() {
  let valid = 'R1';
  let n = 1;
  const post = vi
    .spyOn(axios, 'post')
    .mockImplementation(async (_url, body) => {
      const sent = (body as { refresh_token: string }).refresh_token;
      await new Promise((r) => setTimeout(r, 5));
      if (sent !== valid) {
        throw Object.assign(new Error('revoked'), {
          response: { status: 401 },
        });
      }
      n += 1;
      valid = `R${n}`;
      return {
        data: {
          access_token: `A${n}`,
          refresh_token: valid,
          token_type: 'bearer',
          expires_in: 3600,
        },
      };
    });
  const adapter: AxiosAdapter = async (config: InternalAxiosRequestConfig) => {
    const auth = String(config.headers.get('Authorization') ?? '');
    const ok = auth === 'Bearer A2';
    const response = {
      data: { ok },
      status: ok ? 200 : 401,
      statusText: '',
      headers: {},
      config,
    };
    if (!ok)
      throw new AxiosError(
        'unauthorized',
        'ERR_BAD_REQUEST',
        config,
        null,
        response,
      );
    return response;
  };
  api.defaults.adapter = adapter;
  return post;
}

const originalAdapter = api.defaults.adapter;

const pair = (a: string, r: string): TokenPair => ({
  access_token: a,
  refresh_token: r,
  token_type: 'bearer' as const,
  expires_in: 3600,
});
const http = (status: number) =>
  Object.assign(new Error(`http ${status}`), { response: { status } });

describe('api client refresh', () => {
  beforeEach(() => {
    useAuthStore.getState().clear(); // also drops any leaked in-flight refresh
    localStorage.setItem('pycaret.refresh_token', 'R1');
    useAuthStore.setState({
      accessToken: 'A1',
      refreshToken: 'R1',
      user: null,
    });
  });
  afterEach(() => {
    vi.restoreAllMocks();
    api.defaults.adapter = originalAdapter;
  });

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
    const [ok, res] = await Promise.all([
      useAuthStore.getState().refresh(),
      api.get('/x'),
    ]);
    expect(ok).toBe(true);
    expect(res.data.ok).toBe(true);
    expect(post).toHaveBeenCalledTimes(1);
  });

  it('a genuine refresh failure clears the session', async () => {
    vi.spyOn(axios, 'post').mockRejectedValue(http(401));
    expect(await useAuthStore.getState().refresh()).toBe(false);
    expect(useAuthStore.getState().refreshToken).toBeNull();
    expect(localStorage.getItem('pycaret.refresh_token')).toBeNull();
  });

  it('logout during an in-flight refresh stays logged out', async () => {
    let resolve!: (v: unknown) => void;
    vi.spyOn(axios, 'post').mockReturnValue(
      new Promise((r) => (resolve = r)) as never,
    );
    const p = useAuthStore.getState().refresh();
    useAuthStore.getState().clear();
    resolve({ data: pair('A2', 'R2') });
    expect(await p).toBe(false);
    expect(useAuthStore.getState().accessToken).toBeNull();
    expect(localStorage.getItem('pycaret.refresh_token')).toBeNull();
  });

  it('login as another user during a flight keeps the new tokens', async () => {
    let reject!: (e: unknown) => void;
    vi.spyOn(axios, 'post').mockReturnValue(
      new Promise((_, r) => (reject = r)) as never,
    );
    const p = useAuthStore.getState().refresh();
    useAuthStore.getState().clear();
    useAuthStore.getState().setTokens(pair('B1', 'RB1'));
    reject(http(401));
    expect(await p).toBe(false);
    expect(useAuthStore.getState().accessToken).toBe('B1');
    expect(useAuthStore.getState().refreshToken).toBe('RB1');
  });

  it('a post-logout refresh does not join the stale flight', async () => {
    const post = vi
      .spyOn(axios, 'post')
      .mockReturnValue(new Promise(() => {}) as never);
    void useAuthStore.getState().refresh();
    useAuthStore.getState().clear();
    useAuthStore.getState().setTokens(pair('B1', 'RB1'));
    void useAuthStore.getState().refresh();
    expect(post).toHaveBeenCalledTimes(2);
    expect(
      (post.mock.calls[1][1] as { refresh_token: string }).refresh_token,
    ).toBe('RB1');
  });

  it('multi-tab: reads the latest stored token before sending', async () => {
    const post = vi
      .spyOn(axios, 'post')
      .mockResolvedValue({ data: pair('A3', 'R3') });
    localStorage.setItem('pycaret.refresh_token', 'R-other-tab');
    expect(await useAuthStore.getState().refresh()).toBe(true);
    expect(
      (post.mock.calls[0][1] as { refresh_token: string }).refresh_token,
    ).toBe('R-other-tab');
  });

  it('multi-tab: on 401 adopts a token another tab rotated and retries once', async () => {
    const post = vi
      .spyOn(axios, 'post')
      .mockImplementationOnce(async () => {
        localStorage.setItem('pycaret.refresh_token', 'R-other-tab');
        throw http(401);
      })
      .mockResolvedValueOnce({ data: pair('A3', 'R3') });
    expect(await useAuthStore.getState().refresh()).toBe(true);
    expect(post).toHaveBeenCalledTimes(2);
    expect(
      (post.mock.calls[1][1] as { refresh_token: string }).refresh_token,
    ).toBe('R-other-tab');
    expect(useAuthStore.getState().refreshToken).toBe('R3');
  });

  it.each([0, 500, 503])(
    'non-auth failure (%s) keeps the session',
    async (status) => {
      vi.spyOn(axios, 'post').mockRejectedValue(
        status ? http(status) : new Error('Network Error'),
      );
      expect(await useAuthStore.getState().refresh()).toBe(false);
      expect(useAuthStore.getState().refreshToken).toBe('R1');
      expect(useAuthStore.getState().lastRefreshError).not.toBeNull();
    },
  );

  it.each([400, 401, 403])(
    'auth rejection (%s) clears the session',
    async (status) => {
      vi.spyOn(axios, 'post').mockRejectedValue(http(status));
      expect(await useAuthStore.getState().refresh()).toBe(false);
      expect(useAuthStore.getState().refreshToken).toBeNull();
    },
  );

  it('retries without refreshing when the access token changed since the request was sent', async () => {
    const post = vi.spyOn(axios, 'post');
    api.defaults.adapter = async (config: InternalAxiosRequestConfig) => {
      const auth = String(config.headers.get('Authorization'));
      if (auth === 'Bearer A1') {
        useAuthStore.setState({ accessToken: 'A2' }); // someone else refreshed
        throw new AxiosError('unauthorized', 'ERR_BAD_REQUEST', config, null, {
          data: {},
          status: 401,
          statusText: '',
          headers: {},
          config,
        });
      }
      return {
        data: { ok: true },
        status: 200,
        statusText: '',
        headers: {},
        config,
      };
    };
    const res = await api.get('/x');
    expect(res.data.ok).toBe(true);
    expect(post).not.toHaveBeenCalled();
  });

  it('a refresh after a failed one issues a fresh request', async () => {
    const post = vi
      .spyOn(axios, 'post')
      .mockRejectedValueOnce(http(500))
      .mockResolvedValueOnce({ data: pair('A2', 'R2') });
    expect(await useAuthStore.getState().refresh()).toBe(false);
    expect(await useAuthStore.getState().refresh()).toBe(true);
    expect(post).toHaveBeenCalledTimes(2);
  });
});

describe('errorMessage', () => {
  const ax = (data: unknown) => {
    const config = { headers: {} } as InternalAxiosRequestConfig;
    return new AxiosError('Request failed', 'ERR_BAD_REQUEST', config, null, {
      data,
      status: 422,
      statusText: '',
      headers: {},
      config,
    });
  };

  it('returns string detail as-is', () => {
    // No code: the generic sentence for the status, with the server text kept.
    expect(errorMessage(ax({ detail: 'Email already registered' }))).toBe(
      'Some of the information you entered is not valid. (Email already registered)',
    );
  });

  it('joins Pydantic array detail into one string', () => {
    const msg = errorMessage(
      ax({
        detail: [
          {
            loc: ['body', 'email'],
            msg: 'value is not a valid email address',
            type: 'x',
          },
          { loc: ['body', 'password'], msg: 'too long', type: 'y' },
        ],
      }),
    );
    expect(typeof msg).toBe('string');
    expect(msg).toBe(
      'Some of the information you entered is not valid. (email: value is not a valid email address; password: too long)',
    );
  });

  it('uses message/detail of an object detail', () => {
    expect(errorMessage(ax({ detail: { message: 'nope' } }))).toContain('(nope)');
    expect(errorMessage(ax({ detail: { detail: 'inner' } }))).toContain('(inner)');
  });

  it('falls back to the axios message and plain errors', () => {
    expect(errorMessage(ax({ detail: [] }))).toContain('(Request failed)');
    expect(errorMessage(ax(undefined))).toContain('(Request failed)');
    expect(errorMessage(new Error('Network Error'))).toBe('Network Error');
    expect(errorMessage('boom')).toBe('boom');
  });
});

describe('credential endpoints never trigger a refresh', () => {
  beforeEach(() => {
    useAuthStore.getState().clear();
    // A stale session from before: a failed sign-in must not resurrect it.
    localStorage.setItem('pycaret.refresh_token', 'R-old');
    useAuthStore.setState({ accessToken: null, refreshToken: 'R-old' });
  });
  afterEach(() => {
    vi.restoreAllMocks();
    api.defaults.adapter = originalAdapter;
  });

  it.each([
    '/auth/login',
    '/auth/signup',
    '/auth/logout',
    '/auth/forgot-password',
    '/auth/reset-password',
    '/setup/bootstrap',
  ])('401 from %s is returned as-is', async (url) => {
    const post = vi.spyOn(axios, 'post');
    api.defaults.adapter = async (config: InternalAxiosRequestConfig) => {
      throw new AxiosError('bad credentials', 'ERR_BAD_REQUEST', config, null, {
        data: { detail: 'Invalid email or password' },
        status: 401,
        statusText: '',
        headers: {},
        config,
      });
    };
    await expect(api.post(url, {})).rejects.toMatchObject({ response: { status: 401 } });
    expect(post).not.toHaveBeenCalled();
    expect(useAuthStore.getState().accessToken).toBeNull();
  });
});

describe('authApi.logout', () => {
  afterEach(() => {
    api.defaults.adapter = originalAdapter;
  });

  it('sends the refresh token the server needs to revoke the session', async () => {
    const { authApi } = await import('./endpoints');
    let seen: { url?: string; data?: unknown } = {};
    api.defaults.adapter = async (config: InternalAxiosRequestConfig) => {
      seen = { url: config.url, data: config.data };
      return { data: null, status: 204, statusText: '', headers: {}, config };
    };
    await authApi.logout('R-live');
    expect(seen.url).toBe('/auth/logout');
    expect(JSON.parse(String(seen.data))).toEqual({ refresh_token: 'R-live' });
  });
});
