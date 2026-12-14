import type { DataRequest } from '@/api/requests';

/** Where a request's context lives in the app, when it has a page of its own. */
export function contextPath(wsId: string, r: DataRequest): string | null {
  const { kind, id } = r.context;
  if (kind === 'query' && id) return `/workspaces/${wsId}/queries`;
  if (kind === 'pivot') return `/workspaces/${wsId}/explore`;
  if (kind === 'dataset' && id) return `/workspaces/${wsId}/datasets/${id}`;
  if (kind === 'dashboard' && id) return `/workspaces/${wsId}/dashboards/${id}`;
  return null;
}

/** Where a delivered item can be opened. */
export function deliverablePath(wsId: string, kind: string, id: string): string | null {
  switch (kind) {
    case 'registered_model':
      return `/workspaces/${wsId}/models/${id}`;
    case 'deployment':
      return `/workspaces/${wsId}/deployments`;
    case 'project':
      return `/workspaces/${wsId}/projects/${id}`;
    case 'data_source':
      return `/workspaces/${wsId}/datasets/${id}`;
    case 'dashboard':
      return `/workspaces/${wsId}/dashboards/${id}`;
    case 'query':
      return `/workspaces/${wsId}/queries`;
    case 'pivot':
      return `/workspaces/${wsId}/explore`;
    case 'run':
      return `/runs/${id}`;
    default:
      return null;
  }
}
