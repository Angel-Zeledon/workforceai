/** Shared bits of the deploy-target screens: connection fields per kind, status tones. */
import type { ChipTone } from '@/components/deploy/StatusChip';
import type {
  DeployTargetKind,
  TargetDeploymentState,
  TargetResources,
} from '@/api/types';

export const TARGET_KINDS: DeployTargetKind[] = ['kubernetes', 'sagemaker', 'azureml', 'vertex', 'cloudrun'];

export interface ConnField {
  key: string;
  /** Where the server expects it: plain settings or sealed credentials. */
  part: 'config' | 'credentials';
  required: boolean;
  secret?: boolean;
  multiline?: boolean;
}

/** Fields of the Connect dialog for each kind (Kubernetes also has a mode select). */
export const CONN_FIELDS: Record<DeployTargetKind, ConnField[]> = {
  kubernetes: [
    { key: 'api_server', part: 'config', required: true },
    { key: 'namespace', part: 'config', required: false },
    { key: 'ca_cert', part: 'config', required: false, multiline: true },
    { key: 'token', part: 'credentials', required: true, secret: true },
  ],
  sagemaker: [
    { key: 'region', part: 'config', required: true },
    { key: 'execution_role_arn', part: 'config', required: true },
    { key: 'instance_type', part: 'config', required: false },
    { key: 'access_key_id', part: 'credentials', required: true },
    { key: 'secret_access_key', part: 'credentials', required: true, secret: true },
  ],
  azureml: [
    { key: 'subscription_id', part: 'config', required: true },
    { key: 'resource_group', part: 'config', required: true },
    { key: 'workspace_name', part: 'config', required: true },
    { key: 'tenant_id', part: 'credentials', required: true },
    { key: 'client_id', part: 'credentials', required: true },
    { key: 'client_secret', part: 'credentials', required: true, secret: true },
  ],
  vertex: [
    { key: 'project', part: 'config', required: true },
    { key: 'region', part: 'config', required: true },
    { key: 'service_account_json', part: 'credentials', required: true, secret: true, multiline: true },
  ],
  cloudrun: [
    { key: 'project', part: 'config', required: true },
    { key: 'region', part: 'config', required: true },
    { key: 'service_account_json', part: 'credentials', required: true, secret: true, multiline: true },
  ],
};

/** Fields still missing for a kind (ambient credentials need no secrets, and the cluster address is optional). */
export function missingFields(
  kind: DeployTargetKind,
  values: Record<string, string>,
  ambient: boolean,
): string[] {
  return CONN_FIELDS[kind]
    .filter((f) => f.required && !(ambient && (f.part === 'credentials' || f.key === 'api_server')))
    .filter((f) => !(values[f.key] ?? '').trim())
    .map((f) => f.key);
}

export const targetTone = (status: string): ChipTone =>
  status === 'ok' ? 'success' : status === 'error' || status === 'failed' ? 'danger' : 'neutral';

export const stateTone: Record<TargetDeploymentState, ChipTone> = {
  pending: 'neutral',
  deploying: 'accent',
  ready: 'success',
  degraded: 'warn',
  failed: 'danger',
  deleting: 'neutral',
};

export const stateIsBusy = (s: TargetDeploymentState): boolean =>
  s === 'pending' || s === 'deploying' || s === 'deleting';

/** Replica cap (`null`: none) applies to the highest replica count of a deployment. */
export function replicasWithin(max: number, cap: number | null | undefined): boolean {
  return cap == null || max <= cap;
}

export function compactResources(r: TargetResources | null | undefined): TargetResources {
  const out: TargetResources = {};
  if (!r) return out;
  for (const [k, v] of Object.entries(r)) {
    if (v !== null && v !== undefined && v !== '') (out as Record<string, unknown>)[k] = v;
  }
  return out;
}

export const isTargetKind = (v: string): v is DeployTargetKind => (TARGET_KINDS as string[]).includes(v);

