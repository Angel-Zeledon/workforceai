import { useQuery } from '@tanstack/react-query';
import { connectionsApi } from '@/api/endpoints';
import { connectorsApi } from '@/api/connectorsApi';
import type {
  ConnectorCatalog,
  ConnectorField,
  ConnectorGap,
  ConnectorGroup,
  ConnectorSpec,
} from '@/api/connectorsApi';
import type { HelpId } from '@/components/ui/HelpTip';
import { kindLabel } from '@/components/connectionForm.helpers';

/** Help id of a field key (one entry serves every kind that shares the key). */
export function fieldHelpId(key: string): HelpId {
  return `connectors.${key}` as HelpId;
}

/** Help id of the credential box of a spec. */
export function secretHelpId(secret: string): HelpId {
  return `connectors.secret_${secret}` as HelpId;
}

/** Kinds that read a collection / index / key pattern instead of a SQL table. */
export function isCollectionSpec(spec: ConnectorSpec | undefined): boolean {
  return !!spec && !spec.legacy_form && !spec.capabilities.includes('sql') && spec.group !== 'files';
}

export function hasCapability(spec: ConnectorSpec | undefined, cap: ConnectorSpec['capabilities'][number]): boolean {
  return !!spec && spec.capabilities.includes(cap);
}

/** Groups a spec is shown under: its own plus `also_in`. */
export function groupsOf(spec: ConnectorSpec): ConnectorGroup[] {
  return [spec.group, ...(spec.also_in ?? []).filter((g) => g !== spec.group)];
}

export interface GalleryGroup {
  group: ConnectorGroup;
  specs: ConnectorSpec[];
}

/** Specs by group in the server's display order; empty groups are dropped. */
export function groupSpecs(catalog: ConnectorCatalog, matches: (s: ConnectorSpec) => boolean): GalleryGroup[] {
  return catalog.groups
    .map((group) => ({
      group,
      specs: catalog.connectors.filter((s) => groupsOf(s).includes(group) && matches(s)),
    }))
    .filter((g) => g.specs.length > 0);
}

/** Case- and accent-insensitive match of a search text against label, kind, badge and group. */
export function specMatches(spec: ConnectorSpec, query: string, groupNames: string[]): boolean {
  const q = fold(query);
  if (!q) return true;
  return [spec.label, spec.kind, spec.badge, ...groupNames].some((v) => fold(v).includes(q));
}

function fold(text: string): string {
  return text
    .toLowerCase()
    .normalize('NFD')
    .replace(/[̀-ͯ]/g, '')
    .trim();
}

export function gapMatches(gap: ConnectorGap, query: string): boolean {
  const q = fold(query);
  return !q || fold(gap.label).includes(q) || fold(gap.kind).includes(q);
}

/** What a spec field shows when untouched. */
export function fieldValue(f: ConnectorField, values: Record<string, string>): string {
  return values[f.key] ?? f.default ?? '';
}

/** Typed config of the spec's connection fields (numbers, bools; empties dropped). */
export function buildSpecConfig(spec: ConnectorSpec, values: Record<string, string>): Record<string, unknown> {
  const cfg: Record<string, unknown> = {};
  for (const f of spec.fields) {
    const raw = fieldValue(f, values);
    if (raw === '') continue;
    if (f.type === 'number') cfg[f.key] = Number(raw);
    else if (f.type === 'bool') {
      if (raw === 'true') cfg[f.key] = true;
    } else cfg[f.key] = raw;
  }
  return cfg;
}

/** Keys of the required fields that are still empty. */
export function missingSpecFields(spec: ConnectorSpec, values: Record<string, string>): string[] {
  return spec.fields.filter((f) => f.required && !fieldValue(f, values).trim()).map((f) => f.key);
}

/** Per-import options: only filled ones, numbers typed, so an untouched form sends nothing. */
export function buildImportOptions(
  spec: ConnectorSpec | undefined,
  values: Record<string, string>,
): Record<string, unknown> | undefined {
  const out: Record<string, unknown> = {};
  const typed = new Map<string, ConnectorField>((spec?.options ?? []).map((o) => [o.key, o]));
  for (const [k, raw] of Object.entries(values)) {
    if (raw === '' || raw === undefined) continue;
    const f = typed.get(k);
    if (k === 'limit' || k === 'sample_size' || f?.type === 'number') out[k] = Number(raw);
    else if (k === 'incremental_full' || f?.type === 'bool') {
      if (raw === 'true') out[k] = true;
    } else out[k] = raw;
  }
  return Object.keys(out).length > 0 ? out : undefined;
}

/** The catalogue of the old endpoint turned into specs, used while the new one is unavailable. */
export function fallbackCatalog(
  rows: {
    kind: string;
    maturity?: 'stable' | 'beta' | 'experimental';
    available?: boolean;
    missing_package?: string | null;
  }[],
  noSql: ReadonlySet<string>,
): ConnectorCatalog {
  return {
    groups: ['databases'],
    gaps: [],
    connectors: rows.map((r): ConnectorSpec => ({
      kind: r.kind,
      label: kindLabel(r.kind),
      group: 'databases' as const,
      badge: kindLabel(r.kind).slice(0, 2).toUpperCase().padEnd(2, '_'),
      fields: [],
      options: [],
      secret: 'password' as const,
      secret_optional: false,
      capabilities: noSql.has(r.kind) ? ['browse'] : ['sql', 'browse'],
      legacy_form: true,
      registered: true,
      available: r.available,
      missing_package: r.missing_package,
      maturity: r.maturity,
    })),
  };
}

/** The connector catalogue; falls back to the older kinds list when the endpoint fails. */
export function useConnectorCatalog(noSql: ReadonlySet<string>, hidden: ReadonlySet<string> = new Set()) {
  const full = useQuery({
    queryKey: ['connector-catalog'],
    queryFn: () => connectorsApi.catalog(),
    staleTime: Infinity,
    retry: false,
  });
  const kinds = useQuery({
    queryKey: ['datasource-kinds'],
    queryFn: () => connectionsApi.kinds(),
    staleTime: Infinity,
  });
  let catalog: ConnectorCatalog | undefined;
  if (full.data) {
    catalog = { ...full.data, connectors: full.data.connectors.filter((c) => !hidden.has(c.kind)) };
  } else if (full.isError && kinds.data) {
    catalog = fallbackCatalog(
      kinds.data.catalogue.filter((c) => !hidden.has(c.kind)),
      noSql,
    );
  }
  return {
    catalog,
    /** True when `catalog` comes from the connector catalogue endpoint (not the older kinds list). */
    isFull: !!full.data,
    isLoading: full.isLoading || (full.isError && kinds.isLoading),
    error: full.isError ? kinds.error : null,
  };
}
