import { beforeEach, describe, expect, it, vi } from 'vitest';

const http = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() }));
vi.mock('@/api/client', () => ({ api: http }));

import { quoteFilterValue, trackingReportsApi, wandbFormData } from './trackingReports';

describe('trackingReportsApi', () => {
  beforeEach(() => Object.values(http).forEach((f) => f.mockReset()));

  it('compares 2 to 20 runs with a repeated run_id parameter', async () => {
    http.get.mockResolvedValue({ data: { runs: [] } });
    await trackingReportsApi.compare(['a', 'b', 'c']);
    expect(http.get).toHaveBeenCalledWith('/tracking/compare', {
      params: { run_id: ['a', 'b', 'c'] },
      paramsSerializer: { indexes: null },
    });
  });

  it('shapes a single run like a one-run comparison so report blocks work with one run', async () => {
    http.get.mockImplementation(async (url: string) =>
      url.endsWith('/metrics')
        ? { data: { metrics: { acc: [{ step: 0, value: 0.5, timestamp: 1 }] } } }
        : { data: { id: 'r1', name: 'solo', status: 'succeeded', params: { lr: '0.1' }, metrics: { acc: { value: 0.5, step: 0, timestamp: 1 } } } },
    );
    const d = await trackingReportsApi.compare(['r1']);
    expect(d.runs).toEqual([{ id: 'r1', name: 'solo', status: 'succeeded' }]);
    expect(d.params).toEqual([{ key: 'lr', values: ['0.1'], differs: false }]);
    expect(d.metrics).toEqual([{ key: 'acc', values: [0.5] }]);
    expect(d.series.acc).toHaveLength(1);
  });

  it('previews a file with an encoded path', async () => {
    http.get.mockResolvedValue({ data: { kind: 'confusion_matrix' } });
    await trackingReportsApi.previewFile('r1', 'confusion_matrices/val set.json');
    expect(http.get).toHaveBeenCalledWith('/tracking/runs/r1/preview/confusion_matrices/val%20set.json');
  });

  it('searches runs with POST', async () => {
    http.post.mockResolvedValue({ data: { runs: [], total: 0, next_page_token: null } });
    await trackingReportsApi.searchRuns({ project_id: 'p1', max_results: 50 });
    expect(http.post).toHaveBeenCalledWith('/tracking/runs/search', { project_id: 'p1', max_results: 50 });
  });

  it('quotes filter values for the search language', () => {
    expect(quoteFilterValue("it's")).toBe("'it''s'");
  });

  it('saves a report with PUT (a new version)', async () => {
    http.put.mockResolvedValue({ data: { id: 'rep' } });
    await trackingReportsApi.saveReport('rep', { title: 'T', content: { blocks: [] }, note: 'n' });
    expect(http.put).toHaveBeenCalledWith('/tracking/reports/rep', { title: 'T', content: { blocks: [] }, note: 'n' });
  });

  it('asks the export endpoint for the format and version, with the bearer client', async () => {
    http.get.mockResolvedValue({ data: new Blob(['x']) });
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined);
    URL.createObjectURL = vi.fn(() => 'blob:x');
    URL.revokeObjectURL = vi.fn();
    await trackingReportsApi.downloadReport('rep', 'pdf', 'weekly', 2);
    expect(http.get).toHaveBeenCalledWith('/tracking/reports/rep/export', {
      params: { format: 'pdf', version: 2 },
      responseType: 'blob',
    });
    expect(click).toHaveBeenCalled();
    click.mockRestore();
  });

  it('posts the server import as JSON', async () => {
    http.post.mockResolvedValue({ data: { id: 'j' } });
    const body = { url: 'https://x', project_id: 'p', max_runs: 10, include_artifacts: false, include_models: false };
    await trackingReportsApi.importMlflow('w1', body);
    expect(http.post).toHaveBeenCalledWith('/workspaces/w1/tracking/imports/mlflow', body);
  });

  it('posts W&B files as multipart form data', async () => {
    http.post.mockResolvedValue({ data: { id: 'j' } });
    const csv = new File(['a'], 'runs.csv');
    const h = new File(['[]'], 'h.json');
    await trackingReportsApi.importWandb('w1', { project_id: 'p', runs_csv: csv, history: [h] });
    const [url, form, cfg] = http.post.mock.calls[0]!;
    expect(url).toBe('/workspaces/w1/tracking/imports/wandb');
    expect(form).toBeInstanceOf(FormData);
    expect((form as FormData).get('project_id')).toBe('p');
    expect((form as FormData).get('runs_csv')).toBe(csv);
    expect((form as FormData).getAll('history')).toEqual([h]);
    expect(cfg.headers['Content-Type']).toBe('multipart/form-data');
  });

  it('builds the form without absent parts', () => {
    const form = wandbFormData({ project_id: 'p', history: [] });
    expect([...form.keys()]).toEqual(['project_id']);
  });
});
