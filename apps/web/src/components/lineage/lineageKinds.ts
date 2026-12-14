/** Colours, order and vocabulary of the entity graph (kinds come from the server registry). */
import type { EntityGroup } from '@/api/entities';

/** Full class strings so the Tailwind JIT sees them. Node fill is drawn at 10% opacity. */
export const GROUP_CLASS: Record<EntityGroup, string> = {
  data: 'fill-accent-500 stroke-accent-500',
  ml: 'fill-success-500 stroke-success-500',
  serve: 'fill-danger-500 stroke-danger-500',
  work: 'fill-warn-500 stroke-warn-500',
  genai: 'fill-purple-500 stroke-purple-500',
  bi: 'fill-sky-500 stroke-sky-500',
  agent: 'fill-pink-500 stroke-pink-500',
  other: 'fill-ink-500 stroke-ink-500',
};

/** Small coloured dot beside a group name (HTML, not SVG). */
export const GROUP_DOT: Record<EntityGroup, string> = {
  data: 'bg-accent-500',
  ml: 'bg-success-500',
  serve: 'bg-danger-500',
  work: 'bg-warn-500',
  genai: 'bg-purple-500',
  bi: 'bg-sky-500',
  agent: 'bg-pink-500',
  other: 'bg-ink-500',
};

/** Relations a person can pick when linking two entities by hand (any lowercase word is accepted by the API). */
export const MANUAL_RELATIONS = ['feeds', 'reads', 'uses', 'derived_from', 'documents', 'related_to'] as const;

export function groupOf(group: string | undefined): EntityGroup {
  return (group && group in GROUP_CLASS ? group : 'other') as EntityGroup;
}
