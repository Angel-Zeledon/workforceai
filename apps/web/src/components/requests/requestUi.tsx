/** Small shared pieces of the requests UI: status and priority pills, context links. */
import { useTranslation } from 'react-i18next';
import type { DataRequest, RequestPriority, RequestStatus } from '@/api/requests';

const STATUS_TONE: Record<RequestStatus, string> = {
  open: 'pill-warn',
  accepted: 'pill-accent',
  in_progress: 'pill-accent',
  delivered: 'pill-success',
  declined: 'pill-danger',
  cancelled: 'pill-neutral',
};
const PRIORITY_TONE: Record<RequestPriority, string> = {
  low: 'pill-neutral',
  normal: 'pill-neutral',
  high: 'pill-warn',
  urgent: 'pill-danger',
};

export function RequestStatusPill({ status }: { status: RequestStatus }) {
  const { t } = useTranslation('requests');
  return <span className={STATUS_TONE[status]}>{t(`status.${status}`)}</span>;
}

export function PriorityPill({ priority }: { priority: RequestPriority }) {
  const { t } = useTranslation('requests');
  return <span className={PRIORITY_TONE[priority]}>{t(`priority.${priority}`)}</span>;
}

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
