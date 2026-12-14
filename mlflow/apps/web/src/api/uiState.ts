/**
 * The signed-in person's own shell state (`/auth/me/ui-state`): persona
 * preset, recently opened items, pins and sidebar groups. Account-wide, so it
 * follows them to another device; nobody else can read it.
 */
import { api } from '@/api/client';

export type UiStateKey = 'ui.persona' | 'ui.recents' | 'ui.pins' | 'ui.navGroups' | 'ui.sounds';

export interface UiStateItem<T = unknown> {
  key: UiStateKey;
  /** `null` when nothing is stored. */
  value: T | null;
  updated_at: string | null;
}

/** An entity the person opened (recents) or pinned. */
export interface ShellEntity {
  path: string;
  label: string;
  /** `dataset`, `model`, `endpoint`, `run`, `project`, ... */
  kind: string;
  ws_id?: string;
  /** ISO time it was opened. */
  at?: string;
}

export interface PersonaValue {
  personas: string[];
  dismissed?: boolean;
}

const BASE = '/auth/me/ui-state';

export const uiStateApi = {
  list: () => api.get<{ items: UiStateItem[] }>(BASE).then((r) => r.data.items),
  put: <T extends object>(key: UiStateKey, value: T) =>
    api.put<UiStateItem<T>>(`${BASE}/${key}`, { value }).then((r) => r.data),
  remove: (key: UiStateKey) => api.delete(`${BASE}/${key}`).then(() => undefined),
};
