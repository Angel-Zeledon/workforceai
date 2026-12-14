// @vitest-environment node
import { createHash } from 'node:crypto';
import { existsSync, readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import vm from 'node:vm';
import { beforeEach, describe, expect, it } from 'vitest';

/**
 * The Apps Script file of the Google Sheets integration, run in a Node vm
 * with mocks of UrlFetchApp / CacheService / PropertiesService / Utilities.
 */
const SOURCE = readFileSync(resolve(__dirname, 'fixtures/Code.gs'), 'utf8');

interface FetchCall {
  url: string;
  opts: { headers: Record<string, string>; payload: string };
  body: { columns: string[]; values: unknown[][] };
}
type Reply = { code: number; body?: unknown; headers?: Record<string, string> } | Error;
type Sheet = unknown[][];

interface Rig {
  ctx: Record<string, any>;
  calls: FetchCall[];
  user: Record<string, string>;
  script: Record<string, string>;
  cache: Map<string, string>;
  reply: (c: FetchCall) => Reply;
  run: (name: string, ...args: unknown[]) => Sheet;
  date: (iso: string) => unknown;
}

function makeRig(locale = 'en_US'): Rig {
  const calls: FetchCall[] = [];
  const user: Record<string, string> = {};
  const script: Record<string, string> = {};
  const cache = new Map<string, string>();
  const rig = {
    calls,
    user,
    script,
    cache,
    reply: (c: FetchCall): Reply => ({
      code: 200,
      body: {
        predictions: c.body.values.map((v, i) => ({
          index: i,
          prediction: Number(v[0]) * 2,
          probabilities: { yes: 0.75, no: 0.25 },
        })),
      },
    }),
  } as unknown as Rig;
  const props = (store: Record<string, string>) => ({
    getProperty: (k: string) => store[k] ?? null,
    setProperty: (k: string, v: string) => {
      store[k] = v;
    },
    deleteProperty: (k: string) => {
      delete store[k];
    },
  });
  const ctx = vm.createContext({
    UrlFetchApp: {
      fetch: (url: string, opts: FetchCall['opts']) => {
        const call: FetchCall = { url, opts, body: JSON.parse(opts.payload) };
        calls.push(call);
        const r = rig.reply(call);
        if (r instanceof Error) throw r;
        return {
          getResponseCode: () => r.code,
          getContentText: () => (typeof r.body === 'string' ? r.body : JSON.stringify(r.body ?? {})),
          getHeaders: () => r.headers ?? {},
        };
      },
    },
    CacheService: {
      getUserCache: () => ({
        getAll: (keys: string[]) => Object.fromEntries(keys.filter((k) => cache.has(k)).map((k) => [k, cache.get(k)])),
        putAll: (obj: Record<string, string>) => Object.entries(obj).forEach(([k, v]) => cache.set(k, v)),
      }),
    },
    PropertiesService: { getUserProperties: () => props(user), getScriptProperties: () => props(script) },
    Utilities: {
      DigestAlgorithm: { SHA_256: 'sha256' },
      Charset: { UTF_8: 'utf8' },
      computeDigest: (alg: string, s: string) =>
        Array.from(createHash(alg).update(s, 'utf8').digest()).map((b) => (b > 127 ? b - 256 : b)),
    },
    Session: { getActiveUserLocale: () => locale },
  });
  vm.runInContext(SOURCE, ctx);
  rig.ctx = ctx;
  rig.run = (name, ...args) => (ctx[name] as (...a: unknown[]) => Sheet)(...args);
  rig.date = (iso) => vm.runInContext(`new Date(${JSON.stringify(iso)})`, ctx);
  return rig;
}

const KEY = 'MLFLOW_API_KEY@https://labs.mymlflow.com'; // keys are saved per server
const HEAD = ['age', 'plan'];
const rangeOf = (n: number): Sheet => [HEAD, ...Array.from({ length: n }, (_, i) => [i + 1, 'basic'])];

let rig: Rig;
beforeEach(() => {
  rig = makeRig();
  rig.user[KEY] = 'pck_secret';
});

describe('PREDECIR', () => {
  it('range with headers: one label row plus one answer per data row, one request', () => {
    const out = rig.run('PREDECIR', 'my-model', rangeOf(3));
    expect(out).toEqual([['prediccion'], [2], [4], [6]]);
    expect(rig.calls).toHaveLength(1);
    const c = rig.calls[0]!;
    expect(c.url).toBe('https://labs.mymlflow.com/api/v1/deployments/my-model/predict');
    expect(c.body.columns).toEqual(HEAD);
    expect(c.body.values).toEqual([[1, 'basic'], [2, 'basic'], [3, 'basic']]);
    expect(c.opts.headers['X-API-Key']).toBe('pck_secret');
  });

  it('header range plus a separate values range returns only the answers', () => {
    const out = rig.run('PREDECIR', 'my-model', [HEAD], [[5, 'x'], [6, 'y']]);
    expect(out).toEqual([[10], [12]]);
  });

  it('accepts an address on the configured server', () => {
    rig.run('PREDECIR', 'https://labs.mymlflow.com/api/v1/deployments/zz/predict', rangeOf(1));
    expect(rig.calls[0]!.url).toBe('https://labs.mymlflow.com/api/v1/deployments/zz/predict');
    expect(rig.calls[0]!.opts.headers['X-API-Key']).toBe('pck_secret');
  });

  it('never sends the key to a host named in a formula', () => {
    for (const evil of [
      'https://evil.example/api/v1/deployments/zz/predict',
      'https://evil.example/predict',
      'https://labs.mymlflow.com.evil.example/api/v1/deployments/zz/predict',
      'https://labs.mymlflow.com@evil.example/api/v1/deployments/zz/predict',
      'https://evil.example/?x=https://labs.mymlflow.com/api/v1/deployments/zz/predict',
      'http://labs.mymlflow.com/api/v1/deployments/zz/predict',
    ]) {
      expect(rig.run('PREDECIR', evil, rangeOf(1))[0]![0]).toMatch(/^ERROR: .*model slug/);
    }
    expect(rig.calls).toHaveLength(0);
  });

  it('a saved server address is the only other place a key goes, and has its own key', () => {
    rig.user.MLFLOW_BASE_URL = 'https://self.hosted';
    rig.run('PREDECIR', 'slug-b', rangeOf(1));
    expect(rig.calls[0]!.url).toBe('https://self.hosted/api/v1/deployments/slug-b/predict');
    // the labs.mymlflow.com key is not sent to the other server
    expect(rig.calls[0]!.opts.headers).toEqual({});
    rig.user['MLFLOW_API_KEY@https://self.hosted'] = 'pck_self';
    rig.run('PREDECIR', 'slug-b', [HEAD, [9, 'z']]);
    expect(rig.calls[1]!.opts.headers['X-API-Key']).toBe('pck_self');
  });

  it('uses the deployment prefilled in the script when the endpoint is blank', () => {
    rig.ctx.MLFLOW_DEFAULTS.endpoint = 'prefilled';
    rig.run('PREDECIR', '', rangeOf(1));
    expect(rig.calls[0]!.url).toContain('/deployments/prefilled/predict');
  });

  it('explains a bad range', () => {
    expect(rig.run('PREDECIR', 'm', 5)[0]![0]).toMatch(/header row/);
    expect(rig.run('PREDECIR', 'm', [HEAD])[0]![0]).toMatch(/header row/);
    expect(rig.run('PREDECIR', 'm', [['', ' ']], [[1, 2]])[0]![0]).toMatch(/empty/);
  });

  it('skips blank rows and sends dates as ISO strings', () => {
    const d = rig.date('2026-03-04T05:06:07.000Z');
    const out = rig.run('PREDECIR', 'm', [['n', 'when'], [1, d], ['', ''], [3, '']]);
    expect(out).toEqual([['prediccion'], [2], [''], [6]]);
    expect(rig.calls[0]!.body.values).toEqual([[1, '2026-03-04T05:06:07.000Z'], [3, '']]);
  });
});

describe('batching, cache and limits', () => {
  it('sends identical rows once and caches them for the next call', () => {
    const range: Sheet = [HEAD, [1, 'a'], [1, 'a'], [2, 'b'], [1, 'a']];
    const out = rig.run('PREDECIR', 'm', range);
    expect(out).toEqual([['prediccion'], [2], [2], [4], [2]]);
    expect(rig.calls[0]!.body.values).toHaveLength(2);
    expect(rig.cache.size).toBe(2);
    rig.run('PREDECIR', 'm', range);
    expect(rig.calls).toHaveLength(1);
  });

  it('cache is per endpoint and per header set', () => {
    rig.run('PREDECIR', 'm1', rangeOf(1));
    rig.run('PREDECIR', 'm2', rangeOf(1));
    rig.run('PREDECIR', 'm1', [['plan', 'age'], ['basic', 1]]);
    expect(rig.calls).toHaveLength(3);
  });

  it('cuts big ranges into chunks of 500 unique rows', () => {
    const out = rig.run('PREDECIR', 'm', rangeOf(1200));
    expect(out).toHaveLength(1201);
    expect(rig.calls.map((c) => c.body.values.length)).toEqual([500, 500, 200]);
  });

  it('refuses more rows than the cap before calling anything', () => {
    const out = rig.run('PREDECIR', 'm', rangeOf(5001));
    expect(out[0]![0]).toMatch(/Too many rows \(max 5000\)/);
    expect(rig.calls).toHaveLength(0);
  });

  it('stops before the 30 s limit; finished chunks stay cached so a recalculation resumes', () => {
    rig.reply = (c) => {
      rig.ctx.MLFLOW_LIMITS.BUDGET_MS = -1; // the clock runs out after the first chunk
      return {
        code: 200,
        body: { predictions: c.body.values.map((v, i) => ({ index: i, prediction: Number(v[0]) })) },
      };
    };
    const first = rig.run('PREDECIR', 'm', rangeOf(1000));
    expect(rig.calls).toHaveLength(1);
    expect(first[1]![0]).toBe(1);
    expect(first[501]![0]).toMatch(/Out of time/);
    rig.ctx.MLFLOW_LIMITS.BUDGET_MS = 24000;
    rig.reply = (c) => ({
      code: 200,
      body: { predictions: c.body.values.map((v, i) => ({ index: i, prediction: Number(v[0]) })) },
    });
    const second = rig.run('PREDECIR', 'm', rangeOf(1000));
    expect(rig.calls).toHaveLength(2);
    expect(rig.calls[1]!.body.values).toHaveLength(500);
    expect(second.slice(1).every((r) => typeof r[0] === 'number')).toBe(true);
  });
});

describe('errors read well in the cell', () => {
  const cases: [string, Reply, RegExp][] = [
    ['401 with a key', { code: 401 }, /rejected/],
    ['403', { code: 403 }, /predict scope/],
    ['404', { code: 404 }, /not found/],
    ['429', { code: 429, headers: { 'Retry-After': '12' } }, /again in 12 s/],
    ['500', { code: 502 }, /server failed \(502\)/],
    ['422', { code: 422, body: { detail: 'missing columns: age at /srv/secret.pkl' } }, /^ERROR: The model could not score these rows \(HTTP 422\)/],
    ['413', { code: 413 }, /Too much data/],
    ['network', new Error('getaddrinfo secret-host.internal'), /^ERROR: Could not reach the server\.$/],
    ['garbage', { code: 200, body: 'not json' }, /Unreadable/],
  ];
  it.each(cases)('%s', (_n, reply, re) => {
    rig.reply = () => reply;
    const out = rig.run('PREDECIR', 'm', rangeOf(2));
    expect(out[1]![0]).toMatch(re);
    expect(out[2]![0]).toMatch(re);
  });

  it('cells never carry server text or exception text', () => {
    rig.reply = () => ({ code: 422, body: { detail: 'Traceback /srv/app/model.pkl age=41' } });
    const a = JSON.stringify(rig.run('PREDECIR', 'm', rangeOf(1)));
    rig.reply = () => new Error('secret-host.internal refused');
    const b = JSON.stringify(rig.run('PREDECIR', 'm', [HEAD, [77, 'q']]));
    for (const out of [a, b]) {
      expect(out).not.toMatch(/Traceback|srv|secret|age=41/);
    }
  });

  it('401 without a key asks for it; errors are not cached', () => {
    delete rig.user[KEY];
    rig.reply = () => ({ code: 401 });
    expect(rig.run('PREDECIR', 'm', rangeOf(1))[1]![0]).toMatch(/Missing API key/);
    expect(rig.calls[0]!.opts.headers).toEqual({});
    expect(rig.cache.size).toBe(0);
  });

  it('a failed chunk does not hammer the server with the rest', () => {
    rig.reply = () => ({ code: 429, headers: { 'Retry-After': '5' } });
    rig.run('PREDECIR', 'm', rangeOf(1200));
    expect(rig.calls).toHaveLength(1);
  });

  it('speaks Spanish for Spanish locales', () => {
    const es = makeRig('es_ES');
    es.reply = () => ({ code: 404 });
    expect(es.run('PREDECIR', 'm', rangeOf(1))[1]![0]).toMatch(/Endpoint no encontrado/);
  });
});

describe('PREDECIR_PROB', () => {
  it('without a class: confidence of the predicted class', () => {
    expect(rig.run('PREDECIR_PROB', 'm', rangeOf(2))).toEqual([['prob'], [0.75], [0.75]]);
  });
  it('with a class (case-insensitive)', () => {
    expect(rig.run('PREDECIR_PROB', 'm', rangeOf(1), 'NO')).toEqual([['prob'], [0.25]]);
  });
  it('class with a separate values range', () => {
    expect(rig.run('PREDECIR_PROB', 'm', [HEAD], [[1, 'a']], 'yes')).toEqual([[0.75]]);
  });
  it('unknown class lists the options', () => {
    expect(rig.run('PREDECIR_PROB', 'm', rangeOf(1), 'maybe')[1]![0]).toMatch(/Class "maybe" not found. Options: yes, no/);
  });
  it('models without probabilities say so', () => {
    rig.reply = (c) => ({
      code: 200,
      body: { predictions: c.body.values.map((_v, i) => ({ index: i, prediction: 1 })) },
    });
    expect(rig.run('PREDECIR_PROB', 'm', rangeOf(1))[1]![0]).toMatch(/does not return probabilities/);
  });
  it('shares the cache with PREDECIR', () => {
    rig.run('PREDECIR', 'm', rangeOf(2));
    rig.run('PREDECIR_PROB', 'm', rangeOf(2));
    expect(rig.calls).toHaveLength(1);
  });
});

describe('PREDECIR_DECISION', () => {
  it('reads the yes/no the deployment rule added to each row', () => {
    rig.reply = (c) => ({
      code: 200,
      body: {
        predictions: c.body.values.map((v, i) => ({
          index: i,
          prediction: 1,
          probabilities: { yes: 0.75, no: 0.25 },
          decision: Number(v[0]) > 1 ? 'yes' : 'no',
        })),
      },
    });
    expect(rig.run('PREDECIR_DECISION', 'm', rangeOf(2))).toEqual([['decision'], ['no'], ['yes']]);
  });
  it('says how to turn the rule on when the deployment has none', () => {
    expect(rig.run('PREDECIR_DECISION', 'm', rangeOf(1))[1]![0]).toMatch(/No action rule/);
  });
  it('asks again when the cached answer is older than the decision age', () => {
    rig.run('PREDECIR', 'm', rangeOf(1));
    for (const [k, v] of rig.cache) {
      const item = JSON.parse(v);
      item.t = Date.now() - 3_600_000;
      rig.cache.set(k, JSON.stringify(item));
    }
    rig.run('PREDECIR_DECISION', 'm', rangeOf(1));
    expect(rig.calls).toHaveLength(2);
  });
});

describe('sidebar and key storage', () => {
  it('saves the key in user properties and never hands it back', () => {
    delete rig.user[KEY];
    const st = rig.ctx.mlflowSaveSettings('  pck_abc ', 'https://labs.mymlflow.com/');
    expect(rig.user[KEY]).toBe('pck_abc');
    expect(rig.user.MLFLOW_BASE_URL).toBe('https://labs.mymlflow.com');
    expect(st).toEqual({ hasKey: true, base: 'https://labs.mymlflow.com', host: 'labs.mymlflow.com', isDefault: true, endpoint: '' });
    expect(JSON.stringify(st)).not.toContain('pck_abc');
    expect(JSON.stringify(rig.ctx.mlflowSettingsStatus())).not.toContain('pck_abc');
  });
  it('keys are kept per server: a new address starts with no key and leaves the old one alone', () => {
    rig.ctx.mlflowSaveSettings('', 'https://self.test');
    expect(rig.user[KEY]).toBe('pck_secret');
    const st = rig.ctx.mlflowSettingsStatus();
    expect(st).toMatchObject({ hasKey: false, host: 'self.test', isDefault: false });
    rig.ctx.mlflowSaveSettings('pck_other', '');
    expect(rig.user['MLFLOW_API_KEY@https://self.test']).toBe('pck_other');
    expect(rig.ctx.mlflowClearKey().hasKey).toBe(false);
    expect(rig.user['MLFLOW_API_KEY@https://self.test']).toBeUndefined();
    expect(rig.user[KEY]).toBe('pck_secret');
  });
  it('refuses a non-https address', () => {
    expect(() => rig.ctx.mlflowSaveSettings('', 'http://x.test')).toThrow();
  });
  it('ignores keys placed in the script properties (visible to every editor)', () => {
    delete rig.user[KEY];
    rig.script['MLFLOW_API_KEY@https://labs.mymlflow.com'] = 'pck_team';
    rig.script.MLFLOW_API_KEY = 'pck_team';
    rig.run('PREDECIR', 'm', rangeOf(1));
    expect(rig.calls[0]!.opts.headers).toEqual({});
    expect(SOURCE).not.toMatch(/getScriptProperties|getScriptCache/);
  });
  it('cached answers belong to the key that fetched them', () => {
    rig.run('PREDECIR', 'm', rangeOf(2));
    rig.run('PREDECIR', 'm', rangeOf(2));
    expect(rig.calls).toHaveLength(1);
    rig.user[KEY] = 'pck_someone_else';
    rig.run('PREDECIR', 'm', rangeOf(2));
    expect(rig.calls).toHaveLength(2);
    delete rig.user[KEY];
    rig.run('PREDECIR', 'm', rangeOf(2));
    expect(rig.calls).toHaveLength(3);
    for (const k of rig.cache.keys()) expect(k).not.toContain('pck_');
  });
  it('the source never writes the key to the sheet or logs it', () => {
    expect(SOURCE).not.toMatch(/SpreadsheetApp\.getActive\w*\(\)\.(getRange|getSheet)/);
    expect(SOURCE).not.toMatch(/Logger\.log|console\./);
    expect(SOURCE).toMatch(/getUserProperties/);
  });
  it('the sidebar page renders for both languages without placeholders left', () => {
    const html = rig.ctx.MLFLOW_SIDEBAR_HTML as string;
    expect(html).toContain('"%LANG%"');
    expect(html).toContain('type="password"');
  });
  it('the defaults line is a single replaceable line', () => {
    expect(SOURCE.match(/^var MLFLOW_DEFAULTS = .*;$/gm)).toHaveLength(1);
  });
});

// The CI container only has apps/web, so the tests run on a snapshot in
// ./fixtures. In a full checkout this fails when the snapshot and the shipped
// files under services/api drift apart (copy them again to fix).
const SHIPPED = resolve(__dirname, '../../../../services/api/pycaret_server/integrations/assets');
describe('fixtures match the shipped files', () => {
  it.skipIf(!existsSync(SHIPPED))('is identical', () => {
    for (const [fixture, shipped] of [['Code.gs', 'sheets/Code.gs']]) {
      expect(readFileSync(resolve(__dirname, 'fixtures', fixture), 'utf8'), fixture).toBe(
        readFileSync(resolve(SHIPPED, shipped), 'utf8'),
      );
    }
  });
});
