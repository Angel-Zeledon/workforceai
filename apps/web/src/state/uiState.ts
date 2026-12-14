/**
 * Hooks over the person's own shell state (`api/uiState.ts`).
 *
 * One query holds every key; writes update the cache first (the shell
 * reacts at once) and then the server. The persona is also cached per user in
 * localStorage so the sidebar does not reorder after the first paint.
 */
import { useCallback, useEffect, useMemo, useRef } from 'react';
import { useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query';
import { uiStateApi, type PersonaValue, type ShellEntity, type UiStateItem, type UiStateKey } from '@/api/uiState';
import { useAuthStore } from '@/state/auth';
import { cleanPersonas, type Persona } from '@/nav/personas';
import type { NavGroupId } from '@/nav/routes';

export const UI_STATE_QUERY = ['me', 'ui-state'] as const;
const LOCAL_PREFIX = 'pycaret-persona:';
/** Recents kept (the server caps at 20). */
export const MAX_RECENTS = 12;

type StateMap = Partial<Record<UiStateKey, unknown>>;

function toMap(items: readonly UiStateItem[]): StateMap {
  const out: StateMap = {};
  for (const i of items) if (i.value != null) out[i.key] = i.value;
  return out;
}

function readLocalPersona(userId: string | null): PersonaValue | undefined {
  if (!userId || typeof localStorage === 'undefined') return undefined;
  try {
    const raw = localStorage.getItem(LOCAL_PREFIX + userId);
    return raw ? (JSON.parse(raw) as PersonaValue) : undefined;
  } catch {
    return undefined;
  }
}

function writeLocalPersona(userId: string | null, value: PersonaValue): void {
  if (!userId || typeof localStorage === 'undefined') return;
  try {
    localStorage.setItem(LOCAL_PREFIX + userId, JSON.stringify(value));
  } catch {
    /* storage full or blocked: the server copy is enough */
  }
}

/** Every stored key of the signed-in person (`{}` while loading or signed out). */
export function useUiStateMap(): { map: StateMap; loaded: boolean } {
  const userId = useAuthStore((s) => s.user?.id ?? null);
  const q = useQuery({
    queryKey: UI_STATE_QUERY,
    queryFn: async () => toMap(await uiStateApi.list()),
    enabled: !!userId,
    staleTime: 5 * 60_000,
    retry: false,
  });
  return { map: q.data ?? {}, loaded: q.isSuccess || q.isError };
}

function setKey(qc: QueryClient, key: UiStateKey, value: unknown) {
  qc.setQueryData<StateMap>(UI_STATE_QUERY, (prev) => ({ ...(prev ?? {}), [key]: value }));
}

/** Store one key: cache first, then the server (a failure leaves the cache; next load re-syncs). */
export function useSaveUiState() {
  const qc = useQueryClient();
  return useCallback(
    (key: UiStateKey, value: object) => {
      setKey(qc, key, value);
      return uiStateApi.put(key, value).catch(() => undefined);
    },
    [qc],
  );
}

export interface PersonaState {
  personas: Persona[];
  /** The person skipped the question (or chose): do not ask again. */
  answered: boolean;
  loaded: boolean;
  save: (personas: readonly Persona[], opts?: { dismissed?: boolean }) => Promise<unknown>;
}

/** The person's persona presets (first = primary). */
export function usePersonas(): PersonaState {
  const userId = useAuthStore((s) => s.user?.id ?? null);
  const { map, loaded } = useUiStateMap();
  const save = useSaveUiState();
  const server = map['ui.persona'] as PersonaValue | undefined;
  const value = server ?? readLocalPersona(userId);
  useEffect(() => {
    if (server) writeLocalPersona(userId, server);
  }, [server, userId]);
  // Keyed by content: the localStorage copy is a new object on every render.
  const personasKey = JSON.stringify(value?.personas ?? []);
  const personas = useMemo(() => cleanPersonas(JSON.parse(personasKey)), [personasKey]);
  const answered = personas.length > 0 || !!value?.dismissed;
  const doSave = useCallback(
    (next: readonly Persona[], opts?: { dismissed?: boolean }) => {
      const v: PersonaValue = { personas: [...next], dismissed: opts?.dismissed ?? false };
      writeLocalPersona(userId, v);
      return save('ui.persona', v);
    },
    [save, userId],
  );
  return { personas, answered, loaded: loaded || !!value, save: doSave };
}

/** Sidebar groups the person opened or closed by hand. */
export function useNavGroupsOpen(): [Partial<Record<NavGroupId, boolean>>, (g: NavGroupId, open: boolean) => void] {
  const { map } = useUiStateMap();
  const save = useSaveUiState();
  const manual = useMemo(
    () => ((map['ui.navGroups'] as { open?: Partial<Record<NavGroupId, boolean>> } | undefined)?.open ?? {}),
    [map],
  );
  const set = useCallback(
    (g: NavGroupId, open: boolean) => void save('ui.navGroups', { open: { ...manual, [g]: open } }),
    [manual, save],
  );
  return [manual, set];
}

/** Items the person opened, newest first. */
export function useRecents(): ShellEntity[] {
  const { map } = useUiStateMap();
  return ((map['ui.recents'] as { items?: ShellEntity[] } | undefined)?.items ?? []).slice(0, MAX_RECENTS);
}

/** The person's pinned items, in their order. */
export function usePins(): [ShellEntity[], (items: ShellEntity[]) => void] {
  const { map } = useUiStateMap();
  const save = useSaveUiState();
  const items = (map['ui.pins'] as { items?: ShellEntity[] } | undefined)?.items ?? [];
  return [items, (next) => void save('ui.pins', { items: next.slice(0, 30) })];
}

/** Recents with `item` first (deduped by path, capped). Pure, for tests. */
export function pushRecent(items: readonly ShellEntity[], item: ShellEntity, max = MAX_RECENTS): ShellEntity[] {
  return [item, ...items.filter((i) => i.path !== item.path)].slice(0, max);
}

/**
 * Records an opened entity: the cache at once, the server at most every few
 * seconds (navigating fast through runs writes once).
 */
export function useRecordRecent(delayMs = 4000): (item: ShellEntity) => void {
  const qc = useQueryClient();
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);
  return useCallback(
    (item: ShellEntity) => {
      // Before the stored list has loaded a write would replace it.
      if (qc.getQueryState(UI_STATE_QUERY)?.status !== 'success') return;
      const prev = (qc.getQueryData<StateMap>(UI_STATE_QUERY)?.['ui.recents'] as { items?: ShellEntity[] } | undefined)
        ?.items;
      if (prev?.[0]?.path === item.path && prev[0].label === item.label) return;
      const next = { items: pushRecent(prev ?? [], item) };
      setKey(qc, 'ui.recents', next);
      clearTimeout(timer.current);
      timer.current = setTimeout(() => {
        const latest = qc.getQueryData<StateMap>(UI_STATE_QUERY)?.['ui.recents'];
        if (latest) void uiStateApi.put('ui.recents', latest as object).catch(() => undefined);
      }, delayMs);
    },
    [qc, delayMs],
  );
}
