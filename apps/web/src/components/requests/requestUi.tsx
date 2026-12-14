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
