import type { ChipTone } from '@/components/deploy/StatusChip';
import type { ActivityEvent, ApprovalAction, InboxCategory, Severity } from '@/api/inbox';

/** `t` of the `inbox` namespace with a dynamic key (keys come from server data, so they cannot be checked at compile time). */
export type DynT = (key: string, options?: Record<string, unknown>) => string;

export function dyn(t: unknown): DynT {
  return t as DynT;
}

/** Translated name of an event (`run.failed` -> "Run failed"); the server's own summary when the verb is new. */
export function eventTitle(t: DynT, e: Pick<ActivityEvent, 'verb' | 'summary'>): string {
  const label = t(`verbs.${e.verb}`, { defaultValue: '' });
  // A verb with no translation returns '' (or the key itself on older i18next): fall back to the summary.
  if (label && !label.startsWith('verbs.')) return label;
  return e.summary || e.verb;
}

/** What the person sees under the title: the summary when it adds something to the translated verb. */
export function eventDetail(t: DynT, e: Pick<ActivityEvent, 'verb' | 'summary' | 'entity_name'>): string | null {
  const title = eventTitle(t, e);
  const parts: string[] = [];
  if (e.summary && e.summary !== title) parts.push(e.summary);
  if (e.entity_name && !parts.some((p) => p.includes(e.entity_name as string))) parts.push(e.entity_name);
  return parts.length ? parts.join(' · ') : null;
}

export function severityTone(s: Severity): ChipTone {
  return s === 'error' ? 'danger' : s === 'warning' ? 'warn' : 'neutral';
}

export function categoryTone(c: InboxCategory): ChipTone {
  switch (c) {
    case 'failure':
      return 'danger';
    case 'approval':
      return 'warn';
    case 'mention':
    case 'request':
      return 'accent';
    default:
      return 'neutral';
  }
}

/** The JSON key each decision route reads the reason from. */
export function reasonKey(path: string): 'reason' | 'rationale' | 'comment' {
  if (path.startsWith('/validations/')) return 'rationale';
  if (path.startsWith('/approvals/')) return 'comment';
  return 'reason';
}

/** Body of a decision request: the action's own body plus the reason under the key its route reads. */
export function actionBody(action: ApprovalAction, reason?: string): Record<string, unknown> {
  const body: Record<string, unknown> = { ...action.body };
  const text = reason?.trim();
  if (text) body[reasonKey(action.path)] = text;
  return body;
}

/** Label of an action button: ownership transfers say accept / decline, the rest approve / reject. */
export function actionLabelKey(kind: string, action: ApprovalAction['action']): string {
  if (kind === 'ownership_transfer') return action === 'approve' ? 'approvals.accept' : 'approvals.decline';
  return action === 'approve' ? 'approvals.approve' : 'approvals.reject';
}

/** In-app target of an event: an internal path only (never a scheme), else null. */
export function safeLink(link: string | null | undefined): string | null {
  return link && link.startsWith('/') && !link.startsWith('//') ? link : null;
}
