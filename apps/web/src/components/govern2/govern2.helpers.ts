import type {
  CatalogCreate,
  CatalogKind,
  ColumnLineage,
  SinkCreate,
  SinkKind,
  TransferValidation,
  TrustState,
} from '@/api/govern2';

/** The seven registry events (same names as the server's `govern2.events.EVENTS`). */
export const REGISTRY_EVENTS = [
  'registry.version_created',
  'registry.version_imported',
  'registry.stage_changed',
  'registry.alias_moved',
  'registry.alias_removed',
  'registry.approval_requested',
  'registry.approval_decided',
] as const;

/** Events a commit-status link may listen to. */
export const CI_EVENTS = [
  'registry.version_created',
  'registry.stage_changed',
  'registry.alias_moved',
  'registry.approval_requested',
  'registry.approval_decided',
] as const;

/** Same rule as the server's commit check: 7 to 64 hex characters. */
export function isCommitSha(value: string): boolean {
  return /^[0-9a-f]{7,64}$/i.test(value.trim());
}

export type ChipTone = 'success' | 'warn' | 'danger' | 'neutral' | 'accent';

export function trustTone(trust: TrustState): ChipTone {
  return trust === 'unknown' ? 'danger' : 'success';
}

export function validationTone(v: TransferValidation): ChipTone {
  if (v === 'approved') return 'success';
  if (v === 'requested') return 'warn';
  return 'neutral';
}

/** Alias names the server accepts: not empty, no control characters, not `latest` or `v<number>`. */
export function aliasProblem(alias: string): 'empty' | 'reserved' | 'long' | null {
  const a = alias.trim();
  if (!a) return 'empty';
  if (a.length > 256) return 'long';
  if (/^(latest|v\d+)$/i.test(a)) return 'reserved';
  return null;
}

export interface ColumnPath {
  column: string;
  dtype: string | null;
  /** Step types the column went through, in order, until the model. */
  steps: string[];
  reachesModel: boolean;
  isTarget: boolean;
}

/**
 * One row per source column: the steps it goes through and whether it reaches the model.
 * Combining steps (PCA...) are followed too, so a column feeding one still reaches the model.
 */
export function columnPaths(lineage: ColumnLineage): ColumnPath[] {
  const byId = new Map(lineage.nodes.map((n) => [n.id, n]));
  const out = new Map<string, { target: string; relation: string }[]>();
  for (const e of lineage.edges) {
    out.set(e.source, [...(out.get(e.source) ?? []), { target: e.target, relation: e.relation }]);
  }
  const rows: ColumnPath[] = [];
  for (const n of lineage.nodes.filter((x) => x.stage === 'source')) {
    const steps: string[] = [];
    let reaches = false;
    let isTarget = false;
    const seen = new Set<string>();
    let frontier = [n.id];
    while (frontier.length > 0) {
      const next: string[] = [];
      for (const id of frontier) {
        if (seen.has(id)) continue;
        seen.add(id);
        for (const e of out.get(id) ?? []) {
          const to = byId.get(e.target);
          if (e.relation === 'model_input') reaches = true;
          else if (e.relation === 'target') isTarget = true;
          else if (!steps.includes(e.relation)) steps.push(e.relation);
          if (to) next.push(to.id);
        }
      }
      frontier = next;
    }
    rows.push({ column: n.name, dtype: n.dtype ?? null, steps, reachesModel: reaches, isTarget });
  }
  return rows;
}

// ───────────────────────────────────────────────────────────── audit streams

export interface SinkForm {
  kind: SinkKind;
  name: string;
  host: string;
  port: string;
  protocol: 'udp' | 'tcp';
  url: string;
  style: 'json' | 'splunk_hec';
  token: string;
  bucket: string;
  prefix: string;
  region: string;
  endpointUrl: string;
  lockMode: 'COMPLIANCE' | 'GOVERNANCE';
  retentionDays: string;
  accessKeyId: string;
  secretAccessKey: string;
  start: 'now' | 'beginning';
}

export const EMPTY_SINK_FORM: SinkForm = {
  kind: 'syslog',
  name: '',
  host: '',
  port: '514',
  protocol: 'udp',
  url: '',
  style: 'json',
  token: '',
  bucket: '',
  prefix: 'audit',
  region: '',
  endpointUrl: '',
  lockMode: 'COMPLIANCE',
  retentionDays: '365',
  accessKeyId: '',
  secretAccessKey: '',
  start: 'now',
};

/** True when the form has what its kind needs. */
export function sinkFormValid(f: SinkForm): boolean {
  if (!f.name.trim()) return false;
  if (f.kind === 'syslog') return !!f.host.trim() && Number(f.port) >= 1 && Number(f.port) <= 65535;
  if (f.kind === 'http') return /^https?:\/\/\S+$/i.test(f.url.trim());
  const days = Number(f.retentionDays);
  return !!f.bucket.trim() && !!f.accessKeyId.trim() && !!f.secretAccessKey.trim() && days >= 1 && days <= 36500;
}

export function buildSinkBody(f: SinkForm): SinkCreate {
  const base = { kind: f.kind, name: f.name.trim(), start: f.start } as const;
  if (f.kind === 'syslog') {
    return { ...base, config: { host: f.host.trim(), port: Number(f.port), protocol: f.protocol } };
  }
  if (f.kind === 'http') {
    return { ...base, config: { url: f.url.trim(), style: f.style }, secret: f.token.trim() || null };
  }
  const config: Record<string, string | number> = {
    bucket: f.bucket.trim(),
    prefix: f.prefix.trim() || 'audit',
    lock_mode: f.lockMode,
    retention_days: Number(f.retentionDays),
  };
  if (f.region.trim()) config.region = f.region.trim();
  if (f.endpointUrl.trim()) config.endpoint_url = f.endpointUrl.trim();
  return {
    ...base,
    config,
    secret: { access_key_id: f.accessKeyId.trim(), secret_access_key: f.secretAccessKey.trim() },
  };
}

// ───────────────────────────────────────────────────────────── catalogs

export interface CatalogForm {
  kind: CatalogKind;
  name: string;
  host: string;
  catalog: string;
  schema: string;
  endpoint: string;
  tenantId: string;
  clientId: string;
  secret: string;
}

export const EMPTY_CATALOG_FORM: CatalogForm = {
  kind: 'unity_catalog',
  name: '',
  host: '',
  catalog: '',
  schema: '',
  endpoint: '',
  tenantId: '',
  clientId: '',
  secret: '',
};

const HTTPS = /^https:\/\/\S+$/i;

export function catalogFormValid(f: CatalogForm): boolean {
  if (!f.name.trim() || !f.secret.trim()) return false;
  if (f.kind === 'unity_catalog') return HTTPS.test(f.host.trim()) && !!f.catalog.trim() && !!f.schema.trim();
  return HTTPS.test(f.endpoint.trim()) && !!f.tenantId.trim() && !!f.clientId.trim();
}

export function buildCatalogBody(f: CatalogForm): CatalogCreate {
  const config: Record<string, string> =
    f.kind === 'unity_catalog'
      ? { host: f.host.trim(), catalog: f.catalog.trim(), schema: f.schema.trim() }
      : { endpoint: f.endpoint.trim(), tenant_id: f.tenantId.trim(), client_id: f.clientId.trim() };
  return { kind: f.kind, name: f.name.trim(), config, secret: f.secret.trim() };
}

/** `ModelName.mlbundle.zip` style file name for a downloaded bundle. */
export function bundleFileName(model: string, version: number): string {
  const safe = model.replace(/[^A-Za-z0-9_-]+/g, '_').slice(0, 60) || 'model';
  return `${safe}-v${version}.mlbundle.zip`;
}

/** Pretty JSON of OpenLineage events as a download blob. */
export function openLineageBlob(events: unknown[]): Blob {
  return new Blob([JSON.stringify(events, null, 2)], { type: 'application/json' });
}
