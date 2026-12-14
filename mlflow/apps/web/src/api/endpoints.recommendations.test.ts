/**
 * Contract test for the `GET /data-sources/{id}/recommendations` binding.
 *
 * The 2026-08-11 gap analysis (§6) found this route fully implemented,
 * mounted and tested server-side with *no* client binding at all. A
 * component test would not have caught that: it mocks `@/api/endpoints`
 * wholesale and would happily pass against a binding that pointed at the
 * wrong URL. So this file mocks one layer lower — the axios instance —
 * and asserts the URL and query params actually put on the wire.
 */

import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { Mock } from 'vitest';
import { dataSourcesApi, pipelineSpecsApi } from './endpoints';
import { api } from './client';

vi.mock('./client', () => ({
  api: { get: vi.fn(), post: vi.fn(), delete: vi.fn() },
  errorMessage: (e: unknown) => String(e),
}));

const get = api.get as unknown as Mock;
const post = api.post as unknown as Mock;
const del = api.delete as unknown as Mock;

const RESPONSE = {
  data_source_id: 'src-1',
  target_column: 'churn',
  recommendations: [],
};

beforeEach(() => {
  vi.clearAllMocks();
  get.mockResolvedValue({ data: RESPONSE });
});

describe('dataSourcesApi.recommendations', () => {
  it('GETs the recommendations route for the data source', async () => {
    const out = await dataSourcesApi.recommendations('src-1');

    expect(get).toHaveBeenCalledWith('/data-sources/src-1/recommendations', {
      params: {},
    });
    // The client's baseURL already carries `/api/v1` — the path here must
    // stay bare, like every other binding in this file.
    expect(get.mock.calls[0][0].startsWith('/api')).toBe(false);
    expect(out).toEqual(RESPONSE);
  });

  it('forwards target_column and sample_rows when supplied', async () => {
    await dataSourcesApi.recommendations('src-1', {
      target_column: 'churn',
      sample_rows: 25,
    });

    expect(get).toHaveBeenCalledWith('/data-sources/src-1/recommendations', {
      params: { target_column: 'churn', sample_rows: 25 },
    });
  });

  it('omits params the caller left out so the server defaults stay authoritative', async () => {
    await dataSourcesApi.recommendations('src-1', { sample_rows: 5 });

    expect(get).toHaveBeenCalledWith('/data-sources/src-1/recommendations', {
      params: { sample_rows: 5 },
    });
  });

  it('treats an explicit empty target_column as a real value, not "unset"', async () => {
    // The server distinguishes `None` (resolve the label from the bound
    // Experiments) from `''` (caller opted out) — see
    // `api/recommendations.py`'s `is not None` check. `null`/`undefined`
    // must drop out; `''` must survive.
    await dataSourcesApi.recommendations('src-1', { target_column: '' });
    expect(get).toHaveBeenCalledWith('/data-sources/src-1/recommendations', {
      params: { target_column: '' },
    });

    get.mockClear();
    await dataSourcesApi.recommendations('src-1', { target_column: null });
    expect(get).toHaveBeenCalledWith('/data-sources/src-1/recommendations', {
      params: {},
    });
  });
});

describe('pipelineSpecsApi recommendation dismissals', () => {
  const DISMISSALS = { spec_family_id: 'fam-1', data_source_id: 'src-1', rules: ['pca_many_variables'] };
  const URL = '/pipeline-specs/spec-1/recommendation-dismissals';

  beforeEach(() => {
    get.mockResolvedValue({ data: DISMISSALS });
    post.mockResolvedValue({ data: DISMISSALS });
    del.mockResolvedValue({ data: { ...DISMISSALS, rules: [] } });
  });

  it('GETs the caller dismissals for the spec', async () => {
    expect(await pipelineSpecsApi.recommendationDismissals('spec-1')).toEqual(DISMISSALS);
    expect(get).toHaveBeenCalledWith(URL);
  });

  it('POSTs one rule to dismiss it', async () => {
    await pipelineSpecsApi.dismissRecommendation('spec-1', 'pca_many_variables');
    expect(post).toHaveBeenCalledWith(URL, { rule: 'pca_many_variables' });
  });

  it('DELETEs one rule, or every rule when none is given', async () => {
    await pipelineSpecsApi.restoreRecommendations('spec-1', 'pca_many_variables');
    expect(del).toHaveBeenCalledWith(URL, { params: { rule: 'pca_many_variables' } });
    del.mockClear();
    await pipelineSpecsApi.restoreRecommendations('spec-1');
    expect(del).toHaveBeenCalledWith(URL, { params: undefined });
  });
});
