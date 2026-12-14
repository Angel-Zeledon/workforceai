import { describe, expect, it } from 'vitest';
import type { TrainingEnvironment } from '@/api/training';
import {
  EMPTY_FORM,
  buildTrainingJobBody,
  inputNameFrom,
  parseHyperValue,
  validateTrainingForm,
  type TrainingFormState,
} from './trainingForm.helpers';
import {
  batchFilename,
  exampleRows,
  flavorFromFilename,
  groupEnvironments,
  isSignatureJson,
  parsePredictRows,
} from './training.helpers';

const form = (over: Partial<TrainingFormState> = {}): TrainingFormState => ({
  ...EMPTY_FORM,
  name: 'resnet',
  repositoryId: 'r1',
  ref: 'main',
  command: 'python train.py',
  ...over,
});

describe('training job form', () => {
  it('needs a name, the code and a command', () => {
    const e = validateTrainingForm(EMPTY_FORM);
    expect(e.name?.key).toBe('required');
    expect(e.repositoryId?.key).toBe('repository');
    expect(e.ref?.key).toBe('required');
    expect(e.command?.key).toBe('required');
    expect(validateTrainingForm(form())).toEqual({});
  });

  it('accepts only zip / tar.gz folders up to 200 MB', () => {
    const big = new File(['x'], 'code.zip');
    Object.defineProperty(big, 'size', { value: 201 * 1024 * 1024 });
    expect(validateTrainingForm(form({ sourceKind: 'upload' })).file?.key).toBe('file');
    expect(validateTrainingForm(form({ sourceKind: 'upload', file: new File(['x'], 'code.rar') })).file?.key).toBe('file');
    expect(validateTrainingForm(form({ sourceKind: 'upload', file: big })).file?.key).toBe('fileTooBig');
    expect(validateTrainingForm(form({ sourceKind: 'upload', file: new File(['x'], 'code.tar.gz') }))).toEqual({});
  });

  it('checks rows, input names and number ranges', () => {
    const e = validateTrainingForm(
      form({
        inputs: [
          { name: 'train', dataSourceId: 'd1', datasetId: '' },
          { name: 'train', dataSourceId: 'd2', datasetId: '' },
          { name: 'bad name', dataSourceId: 'd3', datasetId: '' },
          { name: 'x', dataSourceId: '', datasetId: '' },
        ],
        hyperparameters: [
          { key: 'lr', value: '1' },
          { key: 'lr', value: '2' },
          { key: '', value: '3' },
        ],
        envVars: [{ key: '1BAD', value: 'x' }],
        gpuCount: '17',
        distribution: 'torchrun',
        nodes: '9',
        maxRetries: '6',
        timeoutMinutes: '0',
        memoryGb: '-1',
      }),
    );
    expect(e['inputs.1']?.key).toBe('inputDuplicate');
    expect(e['inputs.2']?.key).toBe('inputName');
    expect(e['inputs.3']?.key).toBe('inputSource');
    expect(e['hyperparameters.1']?.key).toBe('keyDuplicate');
    expect(e['hyperparameters.2']?.key).toBe('key');
    expect(e['envVars.0']?.key).toBe('envKey');
    expect(e.gpuCount).toEqual({ key: 'wholeNumber', values: { min: 0, max: 16 } });
    expect(e.nodes?.key).toBe('wholeNumber');
    expect(e.maxRetries?.key).toBe('wholeNumber');
    expect(e.timeoutMinutes?.key).toBe('wholeNumber');
    expect(e.memoryGb?.key).toBe('positive');
  });

  it('builds the request body, leaving empty options out', () => {
    expect(buildTrainingJobBody(form(), 'p1')).toEqual({
      project_id: 'p1',
      name: 'resnet',
      source: { kind: 'git', repository_id: 'r1', ref: 'main', subdir: null },
      command: 'python train.py',
      resources: { cpu: null, memory_gb: null, gpu_count: 0, gpu_type: null },
      distribution: { kind: 'none' },
      max_retries: 0,
      timeout_minutes: 240,
    });
    const body = buildTrainingJobBody(
      form({
        sourceKind: 'upload',
        subdir: ' train/ ',
        environmentId: 'env-2',
        inputs: [
          { name: 'train', dataSourceId: 'd1', datasetId: '' },
          { name: 'test', dataSourceId: 'd2', datasetId: 'ds-7' },
        ],
        hyperparameters: [
          { key: 'lr', value: '0.001' },
          { key: 'amp', value: 'true' },
          { key: 'arch', value: 'resnet50' },
        ],
        envVars: [{ key: 'MODE', value: 'fast' }],
        connectionIds: ['c1'],
        cpu: '8',
        memoryGb: '30.5',
        gpuCount: '4',
        gpuType: 'A100',
        distribution: 'torchrun',
        nodes: '2',
        processesPerNode: '4',
        agentIds: ['a1', 'a2'],
        maxRetries: '2',
        timeoutMinutes: '60',
        registerName: 'net',
      }),
      'p1',
      'bundle-1',
    );
    expect(body).toEqual({
      project_id: 'p1',
      name: 'resnet',
      source: { kind: 'upload', bundle_id: 'bundle-1', subdir: 'train/' },
      command: 'python train.py',
      environment_id: 'env-2',
      inputs: [
        { name: 'train', kind: 'data_source', id: 'd1' },
        { name: 'test', kind: 'dataset', id: 'ds-7' },
      ],
      hyperparameters: { lr: 0.001, amp: true, arch: 'resnet50' },
      env: { MODE: 'fast' },
      connection_ids: ['c1'],
      resources: { cpu: 8, memory_gb: 30.5, gpu_count: 4, gpu_type: 'A100' },
      distribution: { kind: 'torchrun', nodes: 2, processes_per_node: 4 },
      agent_ids: ['a1', 'a2'],
      max_retries: 2,
      timeout_minutes: 60,
      register: { name: 'net' },
    });
  });

  it('turns values and names into what the code expects', () => {
    expect(parseHyperValue('10')).toBe(10);
    expect(parseHyperValue('-1e-3')).toBe(-0.001);
    expect(parseHyperValue('false')).toBe(false);
    expect(parseHyperValue('adam')).toBe('adam');
    expect(parseHyperValue('')).toBe('');
    expect(inputNameFrom('Sales 2026.csv')).toBe('sales_2026');
    expect(inputNameFrom('***')).toBe('data');
  });
});

describe('training helpers', () => {
  const env = (id: string, name: string, version: number, created_at: string) =>
    ({ id, name, version, created_at }) as TrainingEnvironment;

  it('groups environment versions by name, newest first', () => {
    const groups = groupEnvironments([
      env('e1', 'torch', 1, '2026-12-01T00:00:00Z'),
      env('e3', 'base', 1, '2026-12-02T00:00:00Z'),
      env('e2', 'torch', 2, '2026-12-03T00:00:00Z'),
    ]);
    expect(groups.map(([n, v]) => [n, v.map((x) => x.version)])).toEqual([
      ['torch', [2, 1]],
      ['base', [1]],
    ]);
  });

  it('reads the prediction box', () => {
    expect(parsePredictRows('[{"a": 1}, {"a": 2}]')).toEqual({ ok: true, rows: [{ a: 1 }, { a: 2 }] });
    expect(parsePredictRows('{"a": 1}')).toEqual({ ok: true, rows: [{ a: 1 }] });
    expect(parsePredictRows('[1, 2]')).toEqual({ ok: false, error: 'invalidJson' });
    expect(parsePredictRows('nope')).toEqual({ ok: false, error: 'invalidJson' });
    expect(parsePredictRows(JSON.stringify(Array.from({ length: 1001 }, () => ({}))))).toEqual({
      ok: false,
      error: 'tooMany',
    });
    expect(JSON.parse(exampleRows({ inputs: [{ name: 'age', type: 'double' }, { name: 'city', type: 'string' }], outputs: [] }))).toEqual([
      { age: 0, city: '' },
    ]);
    expect(exampleRows(null)).toBe('[{}]');
  });

  it('checks the signature JSON of an import and guesses the framework', () => {
    expect(isSignatureJson('')).toBe(true);
    expect(isSignatureJson('{"inputs": [{"name": "x", "type": "double"}]}')).toBe(true);
    expect(isSignatureJson('{"inputs": [{"name": "x"}]}')).toBe(false);
    expect(isSignatureJson('[1]')).toBe(false);
    expect(flavorFromFilename('model.ONNX')).toBe('onnx');
    expect(flavorFromFilename('m.joblib')).toBe('sklearn');
    expect(flavorFromFilename('net.pt')).toBe('pytorch');
    expect(flavorFromFilename('bundle.zip')).toBe('');
    expect(batchFilename('Churn model', 'abcdef123456')).toBe('Churn_model-scores-abcdef12.csv');
  });
});
