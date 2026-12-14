// @vitest-environment node
import { existsSync, readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { webcrypto } from 'node:crypto';
import vm from 'node:vm';
import { beforeEach, describe, expect, it } from 'vitest';

/**
 * The Excel custom-functions add-in (functions.js), run in a Node vm with
 * mocks of fetch, OfficeRuntime.storage and CustomFunctions.
 */
const DIR = resolve(__dirname, 'fixtures');
const SOURCE = readFileSync(resolve(DIR, 'functions.js'), 'utf8');
const METADATA = JSON.parse(readFileSync(resolve(DIR, 'functions.json'), 'utf8')) as {
  functions: { id: string; name: string; parameters: { name: string; optional?: boolean }[] }[];
};
const MANIFEST = readFileSync(resolve(DIR, 'manifest.xml'), 'utf8');

interface Call {
  url: string;
  init: { method: string; headers: Record<string, string>; credentials: string; body: string };
  body: { columns: string[]; values: unknown[][] };
}
type Reply = { status: number; body?: unknown; headers?: Record<string, string> } | Error;
type Sheet = unknown[][];

interface Rig {
  ctx: Record<string, any>;
  calls: Call[];
  storage: Map<string, string>;
  reply: (c: Call) => Reply;
  associated: Record<string, unknown>;
  call: (name: string, ...args: unknown[]) => Promise<Sheet>;
}

function makeRig(lang = 'en-US'): Rig {
  const calls: Call[] = [];
  const storage = new Map<string, string>();
  const associated: Record<string, unknown> = {};
  const rig = {
    calls,
    storage,
    associated,
    reply: (c: Call): Reply => ({
      status: 200,
      body: {
        predictions: c.body.values.map((v, i) => ({
          index: i,
          prediction: Number(v[0]) * 2,
          probabilities: { yes: 0.75, no: 0.25 },
        })),
      },
    }),
  } as unknown as Rig;
  const ctx = vm.createContext({
    fetch: async (url: string, init: Call['init']) => {
      const call: Call = { url, init, body: JSON.parse(init.body) };
      calls.push(call);
      const r = rig.reply(call);
      if (r instanceof Error) throw r;
      return {
        ok: r.status >= 200 && r.status < 300,
        status: r.status,
        headers: { get: (k: string) => r.headers?.[k] ?? null },
        json: async () => {
          if (typeof r.body === 'string') throw new Error('not json');
          return r.body ?? {};
        },
      };
    },
    OfficeRuntime: {
      storage: {
        getItem: async (k: string) => storage.get(k) ?? null,
        setItem: async (k: string, v: string) => void storage.set(k, v),
        removeItem: async (k: string) => void storage.delete(k),
      },
    },
    CustomFunctions: { associate: (id: string, fn: unknown) => void (associated[id] = fn) },
    Office: { context: { displayLanguage: lang } },
    crypto: webcrypto,
    TextEncoder,
    Uint8Array,
    Map,
  });
  vm.runInContext(SOURCE, ctx);
  rig.ctx = ctx;
  rig.call = (name, ...args) => (associated[name] as (...a: unknown[]) => Promise<Sheet>)(...args);
  return rig;
}

const KEY = 'mlflow.apiKey@https://labs.mymlflow.com'; // keys are saved per server
const HEAD = ['age', 'plan'];
const rangeOf = (n: number): Sheet => [HEAD, ...Array.from({ length: n }, (_, i) => [i + 1, 'basic'])];

let rig: Rig;
beforeEach(() => {
  rig = makeRig();
  rig.storage.set(KEY, 'pck_secret');
});

describe('registration and metadata', () => {
  it('registers both functions and every one is described in functions.json', () => {
    expect(Object.keys(rig.associated).sort()).toEqual(['PREDECIR', 'PREDECIR_DECISION', 'PREDECIR_PROB']);
    expect(METADATA.functions.map((f) => f.id).sort()).toEqual(['PREDECIR', 'PREDECIR_DECISION', 'PREDECIR_PROB']);
    for (const f of METADATA.functions) {
      expect(f.name).toBe(f.id);
      expect(f.parameters[0]!.name).toBe('endpoint');
    }
  });
  it('the manifest declares the MLFLOW namespace, the shared runtime and the placeholders to fill', () => {
    expect(MANIFEST).toContain('DefaultValue="MLFLOW"');
    expect(MANIFEST).toContain('SharedRuntime');
    expect(MANIFEST).toContain('{{BASE}}/functions.js');
    expect(MANIFEST).toContain('{{BASE}}/functions.json');
    expect(MANIFEST.match(/\{\{[A-Z]+\}\}/g)!.every((p) => p === '{{BASE}}' || p === '{{SITE}}')).toBe(true);
  });
});

describe('PREDECIR', () => {
  it('range with headers: label row + one answer per row, one request, key from add-in storage', async () => {
    const out = await rig.call('PREDECIR', 'my-model', rangeOf(3));
    expect(out).toEqual([['prediccion'], [2], [4], [6]]);
    expect(rig.calls).toHaveLength(1);
    const c = rig.calls[0]!;
    expect(c.url).toBe('https://labs.mymlflow.com/api/v1/deployments/my-model/predict');
    expect(c.body.columns).toEqual(HEAD);
    expect(c.init.headers['X-API-Key']).toBe('pck_secret');
    expect(c.init.credentials).toBe('omit'); // no cookies cross to the server
  });

  it('header range + values range returns only answers', async () => {
    expect(await rig.call('PREDECIR', 'm', [HEAD], [[5, 'x'], [6, 'y']])).toEqual([[10], [12]]);
  });

  it('a saved server address is the only other place a key goes, and has its own key', async () => {
    rig.storage.set('mlflow.baseUrl', 'https://self.hosted/');
    await rig.call('PREDECIR', 'slug-b', rangeOf(1));
    expect(rig.calls[0]!.url).toBe('https://self.hosted/api/v1/deployments/slug-b/predict');
    expect(rig.calls[0]!.init.headers['X-API-Key']).toBeUndefined(); // the labs.mymlflow.com key stays home
    rig.storage.set('mlflow.apiKey@https://self.hosted', 'pck_self');
    await rig.call('PREDECIR', 'slug-b', [HEAD, [9, 'z']]);
    expect(rig.calls[1]!.init.headers['X-API-Key']).toBe('pck_self');
  });

  it('never sends the key to a host named in a formula', async () => {
    for (const evil of [
      'https://evil.example/api/v1/deployments/zz/predict',
      'https://evil.example/predict',
      'https://labs.mymlflow.com.evil.example/api/v1/deployments/zz/predict',
      'https://labs.mymlflow.com@evil.example/api/v1/deployments/zz/predict',
      'https://evil.example/?x=https://labs.mymlflow.com/api/v1/deployments/zz/predict',
      'http://labs.mymlflow.com/api/v1/deployments/zz/predict',
    ]) {
      expect((await rig.call('PREDECIR', evil, rangeOf(1)))[0]![0]).toMatch(/^ERROR: .*model slug/);
    }
    expect(rig.calls).toHaveLength(0);
    await rig.call('PREDECIR', 'https://labs.mymlflow.com/api/v1/deployments/zz/predict', rangeOf(1));
    expect(rig.calls[0]!.init.headers['X-API-Key']).toBe('pck_secret');
  });

  it('works without a key for public deployments (no header sent)', async () => {
    rig.storage.delete(KEY);
    await rig.call('PREDECIR', 'pub', rangeOf(1));
    expect(rig.calls[0]!.init.headers['X-API-Key']).toBeUndefined();
  });

  it('refuses bad endpoints and ranges with a readable cell', async () => {
    expect((await rig.call('PREDECIR', 'http://x.test/predict', rangeOf(1)))[0]![0]).toMatch(/^ERROR: .*model slug/);
    expect((await rig.call('PREDECIR', '', rangeOf(1)))[0]![0]).toMatch(/No endpoint/);
    expect((await rig.call('PREDECIR', 'm', [['a', 'b']]))[0]![0]).toMatch(/header row/);
    expect((await rig.call('PREDECIR', 'm', rangeOf(5001)))[0]![0]).toMatch(/Too many rows/);
    expect(rig.calls).toHaveLength(0);
  });

  it('skips blank rows', async () => {
    const out = await rig.call('PREDECIR', 'm', [['n', 'w'], [1, 'a'], ['', ''], [3, '']]);
    expect(out).toEqual([['prediccion'], [2], [''], [6]]);
    expect(rig.calls[0]!.body.values).toEqual([[1, 'a'], [3, '']]);
  });
});

describe('cache and chunks', () => {
  it('dedupes identical rows, caches them, and saves the cache to add-in storage', async () => {
    const range: Sheet = [HEAD, [1, 'a'], [1, 'a'], [2, 'b']];
    expect(await rig.call('PREDECIR', 'm', range)).toEqual([['prediccion'], [2], [2], [4]]);
    expect(rig.calls[0]!.body.values).toHaveLength(2);
    await rig.call('PREDECIR', 'm', range);
    expect(rig.calls).toHaveLength(1);
    expect(JSON.parse(rig.storage.get('mlflow.cache.v1')!)).toHaveLength(2);
  });

  it('a reopened workbook (fresh runtime, same storage) does not call the model again', async () => {
    await rig.call('PREDECIR', 'm', rangeOf(3));
    const again = makeRig();
    again.storage.set(KEY, 'pck_secret');
    again.storage.set('mlflow.cache.v1', rig.storage.get('mlflow.cache.v1')!);
    expect(await again.call('PREDECIR', 'm', rangeOf(3))).toEqual([['prediccion'], [2], [4], [6]]);
    expect(again.calls).toHaveLength(0);
  });

  it('keeps only the newest rows in storage', async () => {
    rig.ctx.MLFLOW_LIMITS.CACHE_MAX = 10;
    await rig.call('PREDECIR', 'm', rangeOf(40));
    expect(JSON.parse(rig.storage.get('mlflow.cache.v1')!)).toHaveLength(10);
  });

  it('cuts big ranges into chunks of 500', async () => {
    const out = await rig.call('PREDECIR', 'm', rangeOf(1200));
    expect(out).toHaveLength(1201);
    expect(rig.calls.map((c) => c.body.values.length)).toEqual([500, 500, 200]);
  });

  it('stops the remaining chunks when the user cancels the calculation', async () => {
    const inv: { onCanceled?: () => void } = { onCanceled: undefined };
    rig.reply = (c) => {
      inv.onCanceled?.();
      return { status: 200, body: { predictions: c.body.values.map((v, i) => ({ index: i, prediction: v[0] })) } };
    };
    const out = await rig.call('PREDECIR', 'm', rangeOf(1000), undefined, inv);
    expect(rig.calls).toHaveLength(1);
    expect(out[501]![0]).toMatch(/Cancelled/);
  });
});

describe('errors', () => {
  const cases: [string, Reply, RegExp][] = [
    ['401', { status: 401 }, /rejected/],
    ['403', { status: 403 }, /predict scope/],
    ['404', { status: 404 }, /not found/],
    ['429', { status: 429, headers: { 'Retry-After': '7' } }, /again in 7 s/],
    ['500', { status: 503 }, /server failed \(503\)/],
    ['422', { status: 422, body: { detail: 'missing columns: age at /srv/secret.pkl' } }, /^ERROR: The model could not score these rows \(HTTP 422\)/],
    ['413', { status: 413 }, /Too much data/],
    ['network', new Error('getaddrinfo secret-host.internal'), /^ERROR: Could not reach the server\.$/],
    ['garbage', { status: 200, body: 'nope' }, /Unreadable/],
  ];
  it.each(cases)('%s', async (_n, reply, re) => {
    rig.reply = () => reply;
    const out = await rig.call('PREDECIR', 'm', rangeOf(2));
    expect(out[1]![0]).toMatch(re);
    expect(out[2]![0]).toMatch(re);
  });

  it('cells never carry server text or exception text', async () => {
    rig.reply = () => ({ status: 422, body: { detail: 'Traceback /srv/app/model.pkl age=41' } });
    const a = JSON.stringify(await rig.call('PREDECIR', 'm', rangeOf(1)));
    rig.reply = () => new Error('secret-host.internal refused');
    const b = JSON.stringify(await rig.call('PREDECIR', 'm', [HEAD, [77, 'q']]));
    for (const out of [a, b]) expect(out).not.toMatch(/Traceback|srv|secret|age=41/);
  });

  it('cached answers belong to the key that fetched them', async () => {
    await rig.call('PREDECIR', 'm', rangeOf(2));
    await rig.call('PREDECIR', 'm', rangeOf(2));
    expect(rig.calls).toHaveLength(1);
    rig.storage.set(KEY, 'pck_someone_else');
    await rig.call('PREDECIR', 'm', rangeOf(2));
    expect(rig.calls).toHaveLength(2);
    for (const k of JSON.parse(rig.storage.get('mlflow.cache.v1')!).map((p: [string, unknown]) => p[0])) {
      expect(k).not.toContain('pck_');
    }
  });

  it('401 without a key asks for it, and errors are not cached', async () => {
    rig.storage.delete(KEY);
    rig.reply = () => ({ status: 401 });
    expect((await rig.call('PREDECIR', 'm', rangeOf(1)))[1]![0]).toMatch(/Missing API key/);
    expect(rig.storage.has('mlflow.cache.v1') ? JSON.parse(rig.storage.get('mlflow.cache.v1')!) : []).toHaveLength(0);
  });

  it('a failed chunk stops the rest', async () => {
    rig.reply = () => ({ status: 429 });
    await rig.call('PREDECIR', 'm', rangeOf(1200));
    expect(rig.calls).toHaveLength(1);
  });

  it('speaks Spanish in Spanish Office', async () => {
    const es = makeRig('es-ES');
    es.reply = () => ({ status: 404 });
    expect((await es.call('PREDECIR', 'm', rangeOf(1)))[1]![0]).toMatch(/Endpoint no encontrado/);
  });
});

describe('PREDECIR_PROB', () => {
  it('confidence of the predicted class by default', async () => {
    expect(await rig.call('PREDECIR_PROB', 'm', rangeOf(2))).toEqual([['prob'], [0.75], [0.75]]);
  });
  it('a cell after a full range is the class (Excel passes it as a 1x1 matrix)', async () => {
    expect(await rig.call('PREDECIR_PROB', 'm', rangeOf(1), [['No']])).toEqual([['prob'], [0.25]]);
    expect(await rig.call('PREDECIR_PROB', 'm', rangeOf(1), 'yes')).toEqual([['prob'], [0.75]]);
  });
  it('headers + values + class', async () => {
    expect(await rig.call('PREDECIR_PROB', 'm', [HEAD], [[1, 'a']], 'no')).toEqual([[0.25]]);
  });
  it('unknown class lists the options', async () => {
    expect((await rig.call('PREDECIR_PROB', 'm', rangeOf(1), 'maybe'))[1]![0]).toMatch(/not found. Options: yes, no/);
  });
  it('shares the cache with PREDECIR', async () => {
    await rig.call('PREDECIR', 'm', rangeOf(2));
    await rig.call('PREDECIR_PROB', 'm', rangeOf(2));
    expect(rig.calls).toHaveLength(1);
  });
});

describe('PREDECIR_DECISION', () => {
  it('reads the yes/no the deployment rule added to each row', async () => {
    rig.reply = (c) => ({
      status: 200,
      body: {
        predictions: c.body.values.map((v, i) => ({
          index: i,
          prediction: 1,
          probabilities: { yes: 0.75, no: 0.25 },
          decision: Number(v[0]) > 1 ? 'yes' : 'no',
        })),
      },
    });
    expect(await rig.call('PREDECIR_DECISION', 'm', rangeOf(2))).toEqual([['decision'], ['no'], ['yes']]);
  });
  it('says how to turn the rule on when the deployment has none', async () => {
    expect((await rig.call('PREDECIR_DECISION', 'm', rangeOf(1)))[1]![0]).toMatch(/No action rule/);
  });
});

describe('key handling', () => {
  it('the add-in code never touches the workbook for the key nor logs it', () => {
    expect(SOURCE).not.toMatch(/Excel\.run|worksheet|console\./i);
    expect(SOURCE).toContain('OfficeRuntime.storage');
  });
  it('the task pane writes the key only to OfficeRuntime.storage', () => {
    const pane = readFileSync(resolve(DIR, 'taskpane.js'), 'utf8');
    expect(pane).toContain('OfficeRuntime.storage.setItem(KEY + base');
    expect(pane).toContain('MLFLOW_DEFAULT_BASE');
    expect(pane).not.toMatch(/Excel\.run|localStorage|console\./);
    expect(pane).not.toMatch(/\.value = key|textContent = key/);
  });
});

// The CI container only has apps/web, so the tests run on a snapshot in
// ./fixtures. In a full checkout this fails when the snapshot and the shipped
// files under services/api drift apart (copy them again to fix).
const SHIPPED = resolve(__dirname, '../../../../services/api/pycaret_server/integrations/assets');
describe('fixtures match the shipped files', () => {
  it.skipIf(!existsSync(SHIPPED))('is identical', () => {
    for (const [fixture, shipped] of [['functions.js', 'excel/functions.js'], ['functions.json', 'excel/functions.json'], ['manifest.xml', 'excel/manifest.xml'], ['taskpane.js', 'excel/taskpane.js']]) {
      expect(readFileSync(resolve(__dirname, 'fixtures', fixture), 'utf8'), fixture).toBe(
        readFileSync(resolve(SHIPPED, shipped), 'utf8'),
      );
    }
  });
});
