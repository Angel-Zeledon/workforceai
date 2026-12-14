import { describe, expect, it } from 'vitest';
import type { InboxItem } from '@/api/inbox';
import { cueForInboxItem, cueForNewItems } from './useSoundCues';

const item = (o: Partial<InboxItem>): InboxItem =>
  ({
    id: 'i1', event_id: 'e1', reason: 'r', read: false, category: 'watch', severity: 'info', verb: 'run.succeeded',
    actor: null, ...o,
  }) as InboxItem;

describe('inbox cues', () => {
  it('maps categories to cues', () => {
    expect(cueForInboxItem(item({ category: 'mention' }))).toBe('mention');
    expect(cueForInboxItem(item({ category: 'approval' }))).toBe('approval');
    expect(cueForInboxItem(item({ category: 'failure' }))).toBe('failure');
    expect(cueForInboxItem(item({ category: 'system', severity: 'warning' }))).toBe('alert');
    expect(cueForInboxItem(item({ category: 'watch' }))).toBe('success');
    expect(cueForInboxItem(item({ category: 'watch', verb: 'run.failed' }))).toBe('failure');
  });
  it('picks the most urgent cue of a burst and skips seen, read and own items', () => {
    const items = [
      item({ id: 'a', category: 'mention' }),
      item({ id: 'b', category: 'approval' }),
      item({ id: 'c', category: 'system', severity: 'error' }),
    ];
    expect(cueForNewItems(items, new Set(), null)).toBe('alert');
    expect(cueForNewItems(items, new Set(['c']), null)).toBe('approval');
    expect(cueForNewItems(items, new Set(['b', 'c']), null)).toBe('mention');
    expect(cueForNewItems([item({ id: 'z', read: true })], new Set(), null)).toBeNull();
    expect(cueForNewItems([item({ id: 'y', actor: { id: 'me', name: 'Me' } })], new Set(), 'me')).toBeNull();
  });
});
