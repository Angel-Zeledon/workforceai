/** Entity graph: global search, the lineage of one entity and links added by hand (see `api/search.py`). */
import { api } from '@/api/client';

/** Groups of kinds, in the order the UI lists them. */
export const ENTITY_GROUPS = ['data', 'ml', 'serve', 'work', 'genai', 'bi', 'agent', 'other'] as const;
export type EntityGroup = (typeof ENTITY_GROUPS)[number];

export interface EntityRef {
  kind: string;
  id: string;
}

export interface EntityHit extends EntityRef {
  label: string;
  group: EntityGroup;
  /** Page that opens it; `null` for kinds without a page of their own. */
  url: string | null;
  workspace_id: string;
  project_id: string | null;
  score?: number;
}

export interface SearchResponse {
  query: string;
  results: EntityHit[];
  counts: Record<string, number>;
  truncated: boolean;
  too_short: boolean;
}

export interface EntityNode extends EntityRef {
  label: string;
  url?: string | null;
  group?: EntityGroup;
  /** The entity is in the lineage but no longer exists (or is in another workspace). */
  stale?: boolean;
  /** In a project the caller cannot read: only the kind and a short id are shown. */
  restricted?: boolean;
  hops?: number;
}

export interface LineageSummary {
  runs: number;
  model_versions: number;
  models: number;
  deployments: number;
  live_deployments: number;
  predictions: number;
  dashboards: number;
  reports: number;
  agents: number;
  queries: number;
  notebooks: number;
  workflows: number;
  features: number;
}

export interface StoredLink {
  id: string;
  direction: 'up' | 'down';
  relation: string;
  manual: boolean;
  other: EntityRef & { label: string; url: string | null };
}

export interface EntityLineage {
  root: { kind: string; id: string; label: string | null };
  entity: EntityHit;
  upstream: Record<string, EntityNode[]>;
  downstream: Record<string, EntityNode[]>;
  impact: LineageSummary;
  links: StoredLink[];
  truncated: boolean;
}

export interface GraphNode extends EntityNode {
  [attr: string]: unknown;
}

export interface GraphEdge {
  source: EntityRef;
  target: EntityRef;
  relation: string;
}

export interface LineageGraphData {
  root: EntityRef | null;
  nodes: GraphNode[];
  edges: GraphEdge[];
  truncated: boolean;
}

export interface EntityKindInfo {
  kind: string;
  group: EntityGroup;
  available: boolean;
  searchable: boolean;
  has_page: boolean;
}

export const entitiesApi = {
  search: (wsId: string, q: string, opts?: { kinds?: string[]; limit?: number; perKind?: number; signal?: AbortSignal }) =>
    api
      .get<SearchResponse>(`/workspaces/${wsId}/search`, {
        params: {
          q,
          ...(opts?.kinds?.length ? { kinds: opts.kinds.join(',') } : {}),
          ...(opts?.limit ? { limit: opts.limit } : {}),
          ...(opts?.perKind ? { per_kind: opts.perKind } : {}),
        },
        signal: opts?.signal,
      })
      .then((r) => r.data),
  kinds: (wsId: string) =>
    api.get<{ groups: EntityGroup[]; kinds: EntityKindInfo[] }>(`/workspaces/${wsId}/entities/kinds`).then((r) => r.data),
  get: (wsId: string, kind: string, id: string) =>
    api.get<EntityHit>(`/workspaces/${wsId}/entities/${kind}/${id}`).then((r) => r.data),
  lineage: (wsId: string, kind: string, id: string, depth = 6) =>
    api
      .get<EntityLineage>(`/workspaces/${wsId}/entities/${kind}/${id}/lineage`, { params: { depth } })
      .then((r) => r.data),
  graph: (wsId: string, root?: EntityRef | null, opts?: { direction?: 'up' | 'down' | 'both'; depth?: number }) =>
    api
      .get<LineageGraphData>(`/workspaces/${wsId}/lineage/graph`, {
        params: root
          ? { node_kind: root.kind, node_id: root.id, direction: opts?.direction ?? 'both', depth: opts?.depth ?? 4 }
          : undefined,
      })
      .then((r) => r.data),
  createLink: (wsId: string, body: { source: EntityRef; target: EntityRef; relation: string; note?: string }) =>
    api.post<{ id: string }>(`/workspaces/${wsId}/lineage/links`, body).then((r) => r.data),
  deleteLink: (wsId: string, linkId: string) => api.delete(`/workspaces/${wsId}/lineage/links/${linkId}`).then(() => undefined),
};
