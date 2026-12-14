import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('@/api/client', () => ({
  api: { get: vi.fn(), post: vi.fn(), put: vi.fn(), patch: vi.fn(), delete: vi.fn() },
}));

import { api } from '@/api/client';
import { ragopsApi, runActive } from '@/api/ragops';

const ok = (data: unknown = {}) => Promise.resolve({ data });

describe('ragopsApi', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    for (const m of ['get', 'post', 'put', 'patch', 'delete'] as const) vi.mocked(api[m]).mockReturnValue(ok() as never);
  });

  it('reads the summary and the pipelines of a workspace', async () => {
    await ragopsApi.summary('w1');
    await ragopsApi.pipelines('w1');
    expect(api.get).toHaveBeenCalledWith('/workspaces/w1/ragops/summary');
    expect(api.get).toHaveBeenCalledWith('/workspaces/w1/ragops/pipelines');
  });

  it('adds a file as multipart and pasted text as JSON', async () => {
    const file = new File(['x'], 'a.txt');
    await ragopsApi.addFile('p1', file);
    const [url, body] = vi.mocked(api.post).mock.calls[0]!;
    expect(url).toBe('/ragops/pipelines/p1/documents');
    expect(body).toBeInstanceOf(FormData);
    await ragopsApi.addText('p1', { name: 'n', text: 't' });
    expect(api.post).toHaveBeenLastCalledWith('/ragops/pipelines/p1/documents/text', { name: 'n', text: 't' });
  });

  it('deploys with a serve name and undeploys with DELETE', async () => {
    await ragopsApi.deploy('p1', 'docs');
    expect(api.post).toHaveBeenCalledWith('/ragops/pipelines/p1/deploy', { serve_name: 'docs' });
    await ragopsApi.undeploy('p1');
    expect(api.delete).toHaveBeenCalledWith('/ragops/pipelines/p1/deploy');
  });

  it('sends the evaluation body as given', async () => {
    await ragopsApi.evaluate('p1', { eval_set_id: 'e1', k_values: [1, 3], judges: ['groundedness'], judge_endpoint: 'j', budget_usd: 1 });
    expect(api.post).toHaveBeenCalledWith('/ragops/pipelines/p1/evaluate', {
      eval_set_id: 'e1',
      k_values: [1, 3],
      judges: ['groundedness'],
      judge_endpoint: 'j',
      budget_usd: 1,
    });
  });

  it('uses the endpoint-scoped guardrail routes and encodes session ids', async () => {
    await ragopsApi.guardrails('ep1');
    expect(api.get).toHaveBeenCalledWith('/llm-endpoints/ep1/guardrails');
    await ragopsApi.session('w1', 'a b/c');
    expect(api.get).toHaveBeenLastCalledWith('/workspaces/w1/ragops/sessions/a%20b%2Fc');
  });

  it('knows which runs are still moving', () => {
    expect(runActive({ status: 'queued' })).toBe(true);
    expect(runActive({ status: 'running' })).toBe(true);
    expect(runActive({ status: 'succeeded' })).toBe(false);
    expect(runActive(undefined)).toBe(false);
  });
});
