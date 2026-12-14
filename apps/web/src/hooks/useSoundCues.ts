/**
 * Hooks that turn events the UI already observes into sound cues.
 * The engine (`lib/sounds`) applies every rule (settings, quiet hours,
 * hidden tab, rate limit); these only map events to cues.
 */
import { useEffect, useRef } from 'react';
import type { InboxItem } from '@/api/inbox';
import { playCue, type SoundCue } from '@/lib/sounds';

/** Which cue an inbox item deserves. */
export function cueForInboxItem(it: Pick<InboxItem, 'category' | 'severity' | 'verb'>): SoundCue {
  switch (it.category) {
    case 'mention':
      return 'mention';
    case 'approval':
    case 'request':
      return 'approval';
    case 'failure':
      return 'failure';
    case 'system':
      return it.severity === 'info' ? 'success' : 'alert';
    default:
      // watch: a finished thing is good news, a warning is an alert
      if (it.severity === 'error') return 'failure';
      if (it.severity === 'warning') return 'alert';
      return /fail|error/i.test(it.verb) ? 'failure' : 'success';
  }
}

const PRIORITY: SoundCue[] = ['alert', 'approval', 'failure', 'mention', 'success', 'message', 'click'];

/**
 * The cue for a batch of new inbox items (one sound for the burst: the most
 * urgent kind), skipping what the person did themselves.
 */
export function cueForNewItems(items: readonly InboxItem[], seen: ReadonlySet<string>, selfId: string | null): SoundCue | null {
  const fresh = items.filter((i) => !i.read && !seen.has(i.id) && !(selfId && i.actor?.id === selfId));
  if (fresh.length === 0) return null;
  const cues = fresh.map(cueForInboxItem);
  return PRIORITY.find((c) => cues.includes(c)) ?? null;
}

/**
 * Plays when `latest` brings unread items not seen before. The first batch
 * only primes the "seen" set (opening the app must not chime for old items).
 */
export function useInboxSound(latest: readonly InboxItem[] | undefined, selfId: string | null): void {
  const seen = useRef<Set<string> | null>(null);
  useEffect(() => {
    if (!latest) return;
    if (seen.current === null) {
      seen.current = new Set(latest.map((i) => i.id));
      return;
    }
    const cue = cueForNewItems(latest, seen.current, selfId);
    for (const i of latest) seen.current.add(i.id);
    if (cue) playCue(cue);
  }, [latest, selfId]);
}

/** Plays `success`/`failure` once when a long job reaches a terminal state. */
export function useJobFinishedSound(status: string | null | undefined): void {
  const prev = useRef<string | null | undefined>(undefined);
  useEffect(() => {
    const before = prev.current;
    prev.current = status;
    // only a transition seen live counts, not a run that was already finished when opened
    if (before === undefined || before === status || !before) return;
    if (status === 'succeeded') playCue('success', { longJob: true });
    else if (status === 'failed') playCue('failure', { longJob: true });
  }, [status]);
}
