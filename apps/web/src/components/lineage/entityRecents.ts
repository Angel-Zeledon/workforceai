/** Entities recently opened from the command palette (per workspace, this browser only). */
import type { EntityHit } from '@/api/entities';

const MAX = 8;
const key = (wsId: string) => `pycaret.entityRecents.${wsId}`;

export type Recent = Pick<EntityHit, 'kind' | 'id' | 'label' | 'url' | 'group'>;

export function loadRecents(wsId: string): Recent[] {
  try {
    const raw = window.localStorage.getItem(key(wsId));
    const parsed: unknown = raw ? JSON.parse(raw) : [];
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter(
        (r): r is Recent =>
          !!r && typeof r === 'object' && typeof (r as Recent).kind === 'string' && typeof (r as Recent).id === 'string' && typeof (r as Recent).label === 'string',
      )
      .slice(0, MAX);
  } catch {
    return [];
  }
}

/** Put `hit` first (once), keep the newest few. Storage errors (private mode, quota) are ignored. */
export function pushRecent(wsId: string, hit: Recent): Recent[] {
  const next = [
    { kind: hit.kind, id: hit.id, label: hit.label, url: hit.url, group: hit.group },
    ...loadRecents(wsId).filter((r) => !(r.kind === hit.kind && r.id === hit.id)),
  ].slice(0, MAX);
  try {
    window.localStorage.setItem(key(wsId), JSON.stringify(next));
  } catch {
    /* not persisted: the palette still works */
  }
  return next;
}
