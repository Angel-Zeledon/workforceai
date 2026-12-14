/**
 * The "New training job" form: its state, the checks the browser can make
 * before sending, and the request body it becomes (`TrainingJobCreate`).
 * Pure functions, so the rules are tested without rendering the page.
 */
import {
  MAX_CODE_BUNDLE_BYTES,
  type HyperparameterValue,
  type TrainingInput,
  type TrainingJobCreate,
} from '@/api/training';

export interface KeyValueRow {
  key: string;
  value: string;
}

export interface InputRow {
  /** File name the code reads (`<name>.csv`). */
  name: string;
  dataSourceId: string;
  /** '' = the latest version of the data source. */
  datasetId: string;
}

export interface TrainingFormState {
  name: string;
  sourceKind: 'git' | 'upload';
  repositoryId: string;
  ref: string;
  subdir: string;
  file: File | null;
  command: string;
  environmentId: string;
  inputs: InputRow[];
  hyperparameters: KeyValueRow[];
  envVars: KeyValueRow[];
  connectionIds: string[];
  cpu: string;
  memoryGb: string;
  gpuCount: string;
  gpuType: string;
  distribution: 'none' | 'torchrun';
  nodes: string;
  processesPerNode: string;
  agentIds: string[];
  /** '' = bring-your-own agents; else a compute pool of the workspace. */
  poolId: string;
  spot: 'never' | 'prefer' | 'require';
  checkpoint: boolean;
  maxRetries: string;
  timeoutMinutes: string;
  registerName: string;
}

export const EMPTY_FORM: TrainingFormState = {
  name: '',
  sourceKind: 'git',
  repositoryId: '',
  ref: '',
  subdir: '',
  file: null,
  command: '',
  environmentId: '',
  inputs: [],
  hyperparameters: [],
  envVars: [],
  connectionIds: [],
  cpu: '',
  memoryGb: '',
  gpuCount: '0',
  gpuType: '',
  distribution: 'none',
  nodes: '1',
  processesPerNode: '1',
  agentIds: [],
  poolId: '',
  spot: 'never',
  checkpoint: false,
  maxRetries: '0',
  timeoutMinutes: '240',
  registerName: '',
};

/** Bounds the API enforces too (`design-dltrain.md`). */
export const LIMITS = {
  cpu: [1, 512],
  gpuCount: [0, 16],
  nodes: [1, 8],
  processesPerNode: [1, 16],
  maxRetries: [0, 5],
  timeoutMinutes: [1, 10080],
} as const;

/** An error is a `training:form.errors.*` key, with values for its placeholders. */
export interface FieldError {
  key:
    | 'required'
    | 'repository'
    | 'file'
    | 'fileTooBig'
    | 'inputName'
    | 'inputDuplicate'
    | 'inputSource'
    | 'key'
    | 'keyDuplicate'
    | 'envKey'
    | 'wholeNumber'
    | 'positive';
  values?: Record<string, number>;
}

export type FormErrors = Partial<Record<string, FieldError>>;

const INPUT_NAME = /^[A-Za-z0-9_-]{1,64}$/;
const ENV_KEY = /^[A-Za-z_][A-Za-z0-9_]*$/;
const BUNDLE_EXT = /\.(zip|tar\.gz|tgz)$/i;

/** A file name the code can use, from a data source name ("Sales 2026.csv" -> "sales_2026"). */
export function inputNameFrom(label: string): string {
  const base = label
    .replace(/\.(csv|tsv|xlsx?|parquet|json)$/i, '')
    .toLowerCase()
    .replace(/[^a-z0-9_-]+/g, '_')
    .replace(/^_+|_+$/g, '')
    .slice(0, 64);
  return base || 'data';
}

/** "0.01" -> 0.01, "true" -> true, anything else stays text. */
export function parseHyperValue(raw: string): HyperparameterValue {
  const v = raw.trim();
  if (v === 'true') return true;
  if (v === 'false') return false;
  if (v !== '' && /^-?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?$/.test(v)) return Number(v);
  return raw;
}

function wholeNumber(raw: string, [min, max]: readonly [number, number]): FieldError | null {
  const v = raw.trim();
  if (!/^\d+$/.test(v) || Number(v) < min || Number(v) > max) {
    return { key: 'wholeNumber', values: { min, max } };
  }
  return null;
}

function checkRows(rows: KeyValueRow[], prefix: string, keyRule: RegExp | null, errors: FormErrors) {
  const seen = new Set<string>();
  rows.forEach((r, i) => {
    const k = r.key.trim();
    if (!k) errors[`${prefix}.${i}`] = { key: 'key' };
    else if (keyRule && !keyRule.test(k)) errors[`${prefix}.${i}`] = { key: 'envKey' };
    else if (seen.has(k)) errors[`${prefix}.${i}`] = { key: 'keyDuplicate' };
    seen.add(k);
  });
}

/** Field id -> error; empty when the form can be sent. Row fields are `inputs.<i>`, `hyperparameters.<i>`, `envVars.<i>`. */
export function validateTrainingForm(f: TrainingFormState): FormErrors {
  const errors: FormErrors = {};
  if (!f.name.trim()) errors.name = { key: 'required' };
  if (f.sourceKind === 'git') {
    if (!f.repositoryId) errors.repositoryId = { key: 'repository' };
    if (!f.ref.trim()) errors.ref = { key: 'required' };
  } else if (!f.file || !BUNDLE_EXT.test(f.file.name)) {
    errors.file = { key: 'file' };
  } else if (f.file.size > MAX_CODE_BUNDLE_BYTES) {
    errors.file = { key: 'fileTooBig' };
  }
  if (!f.command.trim()) errors.command = { key: 'required' };

  const names = new Set<string>();
  f.inputs.forEach((r, i) => {
    const n = r.name.trim();
    if (!r.dataSourceId) errors[`inputs.${i}`] = { key: 'inputSource' };
    else if (!INPUT_NAME.test(n)) errors[`inputs.${i}`] = { key: 'inputName' };
    else if (names.has(n)) errors[`inputs.${i}`] = { key: 'inputDuplicate' };
    names.add(n);
  });
  checkRows(f.hyperparameters, 'hyperparameters', null, errors);
  checkRows(f.envVars, 'envVars', ENV_KEY, errors);

  if (f.cpu.trim()) {
    const e = wholeNumber(f.cpu, LIMITS.cpu);
    if (e) errors.cpu = e;
  }
  if (f.memoryGb.trim() && !(Number(f.memoryGb) > 0)) errors.memoryGb = { key: 'positive' };
  const gpu = wholeNumber(f.gpuCount, LIMITS.gpuCount);
  if (gpu) errors.gpuCount = gpu;
  if (f.distribution === 'torchrun') {
    const n = wholeNumber(f.nodes, LIMITS.nodes);
    if (n) errors.nodes = n;
    const p = wholeNumber(f.processesPerNode, LIMITS.processesPerNode);
    if (p) errors.processesPerNode = p;
  }
  const r = wholeNumber(f.maxRetries, LIMITS.maxRetries);
  if (r) errors.maxRetries = r;
  const t = wholeNumber(f.timeoutMinutes, LIMITS.timeoutMinutes);
  if (t) errors.timeoutMinutes = t;
  return errors;
}

function rowsToObject<V>(rows: KeyValueRow[], value: (raw: string) => V): Record<string, V> | undefined {
  if (rows.length === 0) return undefined;
  return Object.fromEntries(rows.map((r) => [r.key.trim(), value(r.value)]));
}

/**
 * The request body. `bundleId` is the uploaded folder (upload source); empty
 * optional fields are left out so the server applies its defaults.
 */
export function buildTrainingJobBody(
  f: TrainingFormState,
  projectId: string,
  bundleId?: string,
): TrainingJobCreate {
  const subdir = f.subdir.trim() || null;
  const source: TrainingJobCreate['source'] =
    f.sourceKind === 'git'
      ? { kind: 'git', repository_id: f.repositoryId, ref: f.ref.trim(), subdir }
      : { kind: 'upload', bundle_id: bundleId ?? '', subdir };
  const inputs: TrainingInput[] = f.inputs.map((r) =>
    r.datasetId
      ? { name: r.name.trim(), kind: 'dataset', id: r.datasetId }
      : { name: r.name.trim(), kind: 'data_source', id: r.dataSourceId },
  );
  const body: TrainingJobCreate = {
    project_id: projectId,
    name: f.name.trim(),
    source,
    command: f.command.trim(),
    resources: {
      cpu: f.cpu.trim() ? Number(f.cpu) : null,
      memory_gb: f.memoryGb.trim() ? Number(f.memoryGb) : null,
      gpu_count: Number(f.gpuCount),
      gpu_type: f.gpuType.trim() || null,
    },
    distribution:
      f.distribution === 'torchrun'
        ? { kind: 'torchrun', nodes: Number(f.nodes), processes_per_node: Number(f.processesPerNode) }
        : { kind: 'none' },
    max_retries: Number(f.maxRetries),
    timeout_minutes: Number(f.timeoutMinutes),
  };
  if (f.environmentId) body.environment_id = f.environmentId;
  if (inputs.length) body.inputs = inputs;
  const hp = rowsToObject(f.hyperparameters, parseHyperValue);
  if (hp) body.hyperparameters = hp;
  const env = rowsToObject(f.envVars, (v) => v);
  if (env) body.env = env;
  if (f.connectionIds.length) body.connection_ids = [...f.connectionIds];
  if (f.poolId) {
    body.compute = { pool_id: f.poolId, spot: f.spot, checkpoint: { enabled: f.checkpoint } };
  } else if (f.agentIds.length) body.agent_ids = [...f.agentIds];
  if (f.registerName.trim()) body.register = { name: f.registerName.trim() };
  return body;
}
