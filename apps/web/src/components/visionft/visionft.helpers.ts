/** Pure helpers of the vision fine-tune wizard: steps, checks and the request body. */

import type { VisionCatalog, VisionFinetune, VisionModel } from '@/api/modelBreadth';

export type VisionTask = 'classification' | 'detection';
export const STEPS = ['model', 'data', 'options', 'review'] as const;
export type Step = (typeof STEPS)[number];

/** Settings the server checks against a range; the first three are whole numbers. */
export const HYPER_KEYS = ['epochs', 'batch_size', 'image_size', 'learning_rate', 'val_fraction', 'seed'] as const;
export type HyperKey = (typeof HYPER_KEYS)[number];
const INTEGERS: ReadonlySet<string> = new Set(['epochs', 'batch_size', 'image_size', 'seed']);

export interface WizardState {
  task: VisionTask;
  baseModel: string;
  acceptTerms: boolean;
  bundleId: string;
  bundleName: string;
  name: string;
  projectId: string;
  /** Text of each number field; blank = the server default. */
  hyper: Partial<Record<HyperKey, string>>;
  useGpu: boolean;
  agentId: string;
  registerName: string;
  timeoutMinutes: string;
}

export const INITIAL: WizardState = {
  task: 'classification',
  baseModel: '',
  acceptTerms: false,
  bundleId: '',
  bundleName: '',
  name: '',
  projectId: '',
  hyper: {},
  useGpu: true,
  agentId: '',
  registerName: '',
  timeoutMinutes: '',
};

export type Problem =
  | 'noModel'
  | 'needAck'
  | 'noBundle'
  | 'noName'
  | 'noProject'
  | 'badNumber'
  | 'badTimeout';

export function modelsFor(catalog: VisionCatalog | undefined, task: VisionTask): VisionModel[] {
  return (catalog?.items ?? []).filter((m) => m.task === task);
}

/** The model on screen: the picked one, else the first of the task. */
export function pickedModel(catalog: VisionCatalog | undefined, s: WizardState): VisionModel | undefined {
  const list = modelsFor(catalog, s.task);
  return list.find((m) => m.slug === s.baseModel) ?? list[0];
}

export function parseHyper(text: string | undefined, key: HyperKey): number | null | 'invalid' {
  if (text === undefined || text.trim() === '') return null;
  const n = Number(text.trim().replace(',', '.'));
  if (!Number.isFinite(n)) return 'invalid';
  if (INTEGERS.has(key) && !Number.isInteger(n)) return 'invalid';
  return n;
}

/** `null` when the step can be left, else the first problem. */
export function stepProblem(step: Step, s: WizardState, catalog: VisionCatalog | undefined): Problem | null {
  if (step === 'model') {
    const m = pickedModel(catalog, s);
    if (!m) return 'noModel';
    return m.requires_ack && !s.acceptTerms ? 'needAck' : null;
  }
  if (step === 'data') return s.bundleId ? null : 'noBundle';
  if (step === 'options') {
    if (!s.name.trim()) return 'noName';
    if (!s.projectId) return 'noProject';
    const ranges = catalog?.hyperparameters[s.task] ?? {};
    for (const key of HYPER_KEYS) {
      const v = parseHyper(s.hyper[key], key);
      if (v === 'invalid') return 'badNumber';
      const r = ranges[key];
      if (v !== null && r && (v < r.min || v > r.max)) return 'badNumber';
    }
    if (s.timeoutMinutes.trim() !== '') {
      const n = Number(s.timeoutMinutes);
      if (!Number.isInteger(n) || n < 1 || n > 1440) return 'badTimeout';
    }
  }
  return null;
}

/** Body of `POST /workspaces/{ws}/vision-finetunes`. */
export function buildBody(s: WizardState, catalog: VisionCatalog | undefined): Record<string, unknown> {
  const m = pickedModel(catalog, s);
  const config: Record<string, number> = {};
  for (const key of HYPER_KEYS) {
    const v = parseHyper(s.hyper[key], key);
    if (typeof v === 'number') config[key] = v;
  }
  return {
    project_id: s.projectId,
    name: s.name.trim(),
    task: s.task,
    base_model: m?.slug,
    dataset_bundle_id: s.bundleId,
    ...(Object.keys(config).length ? { config } : {}),
    ...(m?.requires_ack ? { accept_weights_terms: s.acceptTerms } : {}),
    use_gpu: s.useGpu,
    ...(s.agentId ? { agent_id: s.agentId } : {}),
    ...(s.registerName.trim() ? { register_name: s.registerName.trim() } : {}),
    ...(s.timeoutMinutes.trim() ? { timeout_minutes: Number(s.timeoutMinutes) } : {}),
  };
}

export const ACTIVE = new Set(['queued', 'running']);

/** The last epoch reported, as "epoch 3 of 10" parts. */
export function lastEpoch(f: VisionFinetune): { epoch: number; total: number | null } | null {
  const last = f.progress?.[f.progress.length - 1];
  if (!last) return null;
  const total = f.config && typeof f.config.epochs === 'number' ? f.config.epochs : null;
  return { epoch: last.epoch, total };
}
