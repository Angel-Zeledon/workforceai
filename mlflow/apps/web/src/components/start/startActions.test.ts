import { beforeEach, describe, expect, it, vi } from 'vitest';

const m = vi.hoisted(() => ({
  dsList: vi.fn(),
  dsRefresh: vi.fn(),
  projectCreate: vi.fn(),
  specCreate: vi.fn(),
  execute: vi.fn(),
  use: vi.fn(),
  recCreate: vi.fn(),
}));

vi.mock('@/api/endpoints', () => ({
  datasetsApi: { list: m.dsList, refresh: m.dsRefresh },
  projectsApi: { create: m.projectCreate },
  pipelineSpecsApi: { create: m.specCreate, execute: m.execute },
  useCaseTemplatesApi: { use: m.use },
  recommendersApi: { create: m.recCreate },
}));

import {
  buildRecommender,
  datasetColumns,
  latestDataset,
  startOwnModel,
  startTemplateExample,
  withFixes,
  withFreeName,
} from './startActions';

const taken = (code: string) => Object.assign(new Error('taken'), { response: { status: 409, data: { code } } });

beforeEach(() => vi.clearAllMocks());

describe('withFreeName', () => {
  it('tries "name (2)" while the name is taken, and rethrows other errors', async () => {
    const create = vi.fn().mockRejectedValueOnce(taken('project_name_already_exists')).mockResolvedValue('ok');
    await expect(withFreeName('Sales', 'project_name_already_exists', create)).resolves.toBe('ok');
    expect(create.mock.calls.map((c) => c[0])).toEqual(['Sales', 'Sales (2)']);
    const boom = vi.fn().mockRejectedValue(taken('other'));
    await expect(withFreeName('Sales', 'project_name_already_exists', boom)).rejects.toThrow('taken');
    expect(boom).toHaveBeenCalledTimes(1);
  });
});

describe('latestDataset', () => {
  it('takes a snapshot when the table has none and picks the newest usable version', async () => {
    m.dsList
      .mockResolvedValueOnce([])
      .mockResolvedValueOnce([
        { id: 'v3', version: 3, status: 'held', schema_json: { columns: [] } },
        { id: 'v2', version: 2, status: 'active', schema_json: { columns: [{ name: 'a' }, { name: 'b' }] } },
        { id: 'v1', version: 1, status: 'active', schema_json: { columns: [] } },
      ]);
    const d = await latestDataset('ds1');
    expect(m.dsRefresh).toHaveBeenCalledWith('ds1');
    expect(d?.id).toBe('v2');
    expect(datasetColumns(d)).toEqual(['a', 'b']);
  });
});

describe('starting a question', () => {
  const pipeline = {
    task: 'classification' as const,
    target: 'late',
    steps: [{ id: 's', type: 'simple_imputer', columns: ['amount'], params: {}, enabled: true }],
    selection: { mode: 'compare' as const, sort: 'AUC' },
  };

  it('own data: a project for the client, the pipeline on the newest snapshot, then training', async () => {
    m.projectCreate.mockResolvedValue({ id: 'p1' });
    m.specCreate.mockResolvedValue({ id: 'spec1' });
    m.execute.mockResolvedValue({ id: 'run1', status: 'queued' });
    const r = await startOwnModel('w1', {
      project: 'Late invoices',
      description: 'Which invoices will be paid late?',
      pipelineName: 'Late invoices',
      clientId: 'c1',
      datasetId: 'v2',
      pipeline,
    });
    expect(m.projectCreate).toHaveBeenCalledWith('w1', {
      name: 'Late invoices',
      description: 'Which invoices will be paid late?',
      client_id: 'c1',
    });
    expect(m.specCreate).toHaveBeenCalledWith('p1', {
      name: 'Late invoices',
      task: 'classification',
      target_column: 'late',
      dataset_id: 'v2',
      steps: pipeline.steps,
      model_selection: pipeline.selection,
    });
    expect(m.execute).toHaveBeenCalledWith('spec1', {});
    expect(r).toEqual({ projectId: 'p1', specId: 'spec1', run: { id: 'run1', status: 'queued' } });
  });

  it('example data: the template project (with the client), then training', async () => {
    m.use.mockResolvedValue({ project_id: 'p2', pipeline_spec_id: 'spec2' });
    m.execute.mockResolvedValue({ id: 'run2' });
    const r = await startTemplateExample('w1', { id: 'lead-scoring', title: 'Leads' } as never, {
      project: 'Lead scoring',
      description: 'Which leads will buy?',
    });
    expect(m.use).toHaveBeenCalledWith('w1', 'lead-scoring', {
      project_name: 'Lead scoring',
      pipeline_name: 'Leads',
      description: 'Which leads will buy?',
    });
    expect(r.run.id).toBe('run2');
  });

  it('recommender: the guessed columns, default method and list length', async () => {
    m.recCreate.mockResolvedValue({ id: 'rec1' });
    await buildRecommender('w1', 'Product recommendations', 'ds1', { customer: 'cust', product: 'sku', quantity: 'qty' });
    expect(m.recCreate).toHaveBeenCalledWith('w1', {
      name: 'Product recommendations',
      data_source_id: 'ds1',
      user_column: 'cust',
      item_column: 'sku',
      value_column: 'qty',
      time_column: null,
      method: 'auto',
      k: 10,
    });
  });

  it("applies the data doctor's pipeline fixes and ignores the others", () => {
    const out = withFixes(pipeline, [
      { action: 'drop_columns', params: { columns: ['notes'] } },
      { action: 'open_profile', params: {} },
    ]);
    expect(out.steps.some((s) => s.type === 'drop_columns' && s.columns.includes('notes'))).toBe(true);
    expect(out.target).toBe('late');
  });
});
