import type { KitTarget } from '@/api/endpoints';

/** Minimal trial shape the panel needs (a subset of `Trial` / `ResultTrial`). */
export interface PanelTrial {
  id: string;
  model_id: string;
  name: string | null;
  status: string;
  has_artifact: boolean;
  is_baseline?: boolean;
}

/** Succeeded, non-baseline trials with a stored pipeline: the deploy candidates. */
export function selectCandidates<T extends PanelTrial>(trials: T[]): T[] {
  return trials.filter((t) => t.status === 'succeeded' && t.has_artifact && !t.is_baseline);
}

/** Preferred trial when it is a candidate, else the first candidate. */
export function pickDefaultTrial<T extends PanelTrial>(
  trials: T[],
  preferredId?: string | null,
): T | null {
  const candidates = selectCandidates(trials);
  return candidates.find((t) => t.id === preferredId) ?? candidates[0] ?? null;
}

/** File-system-safe stem from a model id. */
export function safeStem(modelId: string): string {
  return modelId.replace(/[^A-Za-z0-9_.-]/g, '_') || 'model';
}

/** A deploy-kit target. `label` is a product name (not translated); the
 * description and steps are catalogue keys in the `deploy` namespace. */
export interface KitInfo {
  target: KitTarget;
  label: string;
  descriptionKey: KitTextKey;
  stepKeys: readonly KitTextKey[];
}

type KitSlug = 'docker' | 'awsEcs' | 'awsSagemaker' | 'azureContainerapps' | 'gcpCloudrun' | 'kubernetes';
type KitTextKey =
  | `kits.${KitSlug}.description`
  | `kits.${KitSlug}.step1`
  | `kits.${KitSlug}.step2`
  | `kits.${KitSlug}.step3`
  | 'kits.readmeNote';

function kit(target: KitTarget, label: string, slug: KitSlug): KitInfo {
  return {
    target,
    label,
    descriptionKey: `kits.${slug}.description`,
    stepKeys: [`kits.${slug}.step1`, `kits.${slug}.step2`, `kits.${slug}.step3`, 'kits.readmeNote'],
  };
}

export const KIT_TARGETS: KitInfo[] = [
  kit('docker', 'Docker', 'docker'),
  kit('aws-ecs', 'AWS ECS', 'awsEcs'),
  kit('aws-sagemaker', 'AWS SageMaker', 'awsSagemaker'),
  kit('azure-containerapps', 'Azure Container Apps', 'azureContainerapps'),
  kit('gcp-cloudrun', 'Google Cloud Run', 'gcpCloudrun'),
  kit('kubernetes', 'Kubernetes', 'kubernetes'),
];

/** Platform choices for an external deployment; `otherLabel` is the translated "Other". */
export function platformOptions(otherLabel: string) {
  return [
    ...KIT_TARGETS.map((k) => ({ value: k.target as string, label: k.label })),
    { value: 'azure-ml', label: 'Azure ML' },
    { value: 'gcp-vertex', label: 'Google Vertex AI' },
    { value: 'other', label: otherLabel },
  ];
}

/** "age:int" lines -> columns; `null` when a line is not `name:dtype`. */
export function parseColumns(text: string): Array<{ name: string; dtype: string }> | null {
  const out: Array<{ name: string; dtype: string }> = [];
  for (const line of text.split('\n')) {
    const l = line.trim();
    if (!l) continue;
    const i = l.lastIndexOf(':');
    if (i < 1 || i === l.length - 1) return null;
    out.push({ name: l.slice(0, i).trim(), dtype: l.slice(i + 1).trim() });
  }
  return out;
}

/** Python snippet that posts a prediction to the monitor URL over plain HTTP. */
export function buildMonitorSnippet(monitorUrl: string): string {
  return [
    'import os',
    'import requests',
    '',
    `MONITOR_URL = "${monitorUrl}"`,
    'HEADERS = {"X-PyCaret-Monitor-Key": os.environ["PYCARET_MONITOR_KEY"]}',
    '',
    'def predict(row: dict):',
    '    pred = model.predict(row)',
    '    try:  # monitoring must never break your predictions',
    '        requests.post(',
    '            MONITOR_URL,',
    '            headers=HEADERS,',
    '            json={"records": [{"features": row, "prediction": pred}]},',
    '            timeout=2,',
    '        )',
    '    except requests.RequestException:',
    '        pass',
    '    return pred',
  ].join('\n');
}
