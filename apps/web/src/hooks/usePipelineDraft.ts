/**
 * Unsaved edits of a pipeline version, kept per person so leaving the editor
 * (or the device) loses nothing. Written to `localStorage` at once and to the
 * server a moment later; whichever copy is newer is offered back.
 *
 * One draft per version (`draft:<family>:<spec>`): saving always creates a new
 * version, so a draft never replaces something saved later.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { projectStateApi, type ProjectStateItem } from '@/api/projectState';
import type { ModelSelection, PipelineSpecStep } from '@/api/types';
import { beforeSignOut } from '@/state/beforeSignOut';

export interface PipelineDraft {
  v: 1;
  specId: string;
  version: number;
  steps: PipelineSpecStep[];
  modelSelection: ModelSelection;
  /** Steps being edited that are not finished yet, by id. */
  open: Record<string, PipelineSpecStep>;
  /** When it was last changed (ms). */
  at: number;
}

const PREFIX = 'mlflow.draft.v1:';
export const DRAFT_SAVE_DELAY_MS = 2000;

const stateKey = (family: string, specId: string) => `draft:${family}:${specId}`;

const isRecord = (v: unknown): v is Record<string, unknown> =>
  typeof v === 'object' && v !== null && !Array.isArray(v);
const isStep = (v: unknown): v is PipelineSpecStep =>
  isRecord(v) &&
  typeof v.id === 'string' &&
  typeof v.type === 'string' &&
  Array.isArray(v.columns) &&
  isRecord(v.params);

/** A stored draft, or `null` when it is not one (never trust storage). */
export function parseDraft(raw: unknown): PipelineDraft | null {
  if (!isRecord(raw) || raw.v !== 1) return null;
  if (typeof raw.specId !== 'string' || typeof raw.version !== 'number' || typeof raw.at !== 'number') return null;
  if (!Array.isArray(raw.steps) || !raw.steps.every(isStep) || !isRecord(raw.modelSelection)) return null;
  const open = isRecord(raw.open)
    ? Object.fromEntries(Object.entries(raw.open).filter((e): e is [string, PipelineSpecStep] => isStep(e[1])))
    : {};
  return {
    v: 1,
    specId: raw.specId,
    version: raw.version,
    steps: raw.steps,
    modelSelection: raw.modelSelection as unknown as ModelSelection,
    open,
    at: raw.at,
  };
}

const localKey = (userId: string, family: string, specId: string) =>
  `${PREFIX}${userId}:${family}:${specId}`;

function readLocal(key: string): PipelineDraft | null {
  try {
    const raw = localStorage.getItem(key);
    return raw ? parseDraft(JSON.parse(raw)) : null;
  } catch {
    return null;
  }
}

/** Every local draft of a pipeline family. */
function localDrafts(userId: string, family: string): PipelineDraft[] {
  const prefix = localKey(userId, family, '');
  const out: PipelineDraft[] = [];
  try {
    for (let i = 0; i < localStorage.length; i++) {
      const key = localStorage.key(i);
      const draft = key?.startsWith(prefix) ? readLocal(key) : null;
      if (draft) out.push(draft);
    }
  } catch {
    /* storage blocked: only the server's */
  }
  return out;
}

/** How safe the edits on screen are: `saving` until the server has them, `offline` when only this browser has them. */
export interface DraftSaveState {
  phase: 'idle' | 'saving' | 'saved' | 'offline' | 'failed';
  /** When the newest copy was kept (ms). */
  at: number | null;
}

export interface PipelineDraftStore {
  /** How the last keep went. */
  state: DraftSaveState;
  /** Newest copy of this version's draft known now. */
  current: PipelineDraft | null;
  /** Newest draft of another version of the same pipeline. */
  other: PipelineDraft | null;
  /** The server has answered (or cannot). */
  settled: boolean;
  /** Keeps a draft; true when this browser could store it. */
  save: (draft: PipelineDraft) => boolean;
  /**
   * Forgets a version's draft, unless another tab has written a newer one
   * since. `at` says which draft is meant (default: the one this tab wrote).
   */
  clear: (specId: string, at?: number) => void;
}

export function usePipelineDraft({
  userId,
  projectId,
  family,
  specId,
  enabled,
  onOtherTab,
}: {
  userId: string | null;
  projectId: string;
  family: string | undefined;
  specId: string;
  enabled: boolean;
  /** Another tab wrote or removed this version's draft in this browser. */
  onOtherTab?: () => void;
}): PipelineDraftStore {
  const qc = useQueryClient();
  const on = enabled && !!userId && !!family && !!projectId;
  const queryKey = useMemo(
    () => ['my-state', userId, projectId, 'drafts', family] as const,
    [userId, projectId, family],
  );
  const remote = useQuery({
    queryKey,
    queryFn: () => projectStateApi.list(projectId, `draft:${family}:`),
    enabled: on,
    staleTime: 30_000,
    retry: 1,
  });

  const [state, setState] = useState<DraftSaveState>({ phase: 'idle', at: null });
  // Another tab changed this version's draft in this browser: re-read the stored copies.
  const [stamp, setStamp] = useState(0);

  const pending = useRef(new Map<string, { draft: PipelineDraft; timer: ReturnType<typeof setTimeout> }>());

  /** `at` of the draft this tab wrote last, by version. */
  const wrote = useRef(new Map<string, number>());

  const send = useCallback(
    (draft: PipelineDraft): Promise<unknown> => {
      if (!family) return Promise.resolve();
      return projectStateApi
        .put(projectId, stateKey(family, draft.specId), draft)
        .then(() => setState((s) => (s.at === draft.at ? { phase: 'saved', at: draft.at } : s)))
        .catch(() => setState((s) => (s.at === draft.at ? { phase: 'offline', at: draft.at } : s))); // the browser's copy stays
    },
    [family, projectId],
  );

  const save = useCallback(
    (draft: PipelineDraft): boolean => {
      if (!on || !userId || !family) return false;
      const before = pending.current.get(draft.specId);
      if (before) clearTimeout(before.timer);
      setState({ phase: 'saving', at: draft.at });
      const timer = setTimeout(() => {
        pending.current.delete(draft.specId);
        send(draft);
      }, DRAFT_SAVE_DELAY_MS);
      pending.current.set(draft.specId, { draft, timer });
      wrote.current.set(draft.specId, draft.at);
      try {
        localStorage.setItem(localKey(userId, family, draft.specId), JSON.stringify(draft));
        return true;
      } catch {
        // Only the server will have it, if it gets there.
        setState((s) => ({ ...s, phase: 'failed' }));
        return false;
      }
    },
    [on, userId, family, send],
  );

  const clear = useCallback(
    (id: string, at?: number) => {
      if (!userId || !family) return;
      const stored = readLocal(localKey(userId, family, id));
      // Another tab's work: not this tab's to throw away.
      if (stored && stored.at !== (at ?? wrote.current.get(id))) return;
      wrote.current.delete(id);
      setState({ phase: 'idle', at: null });
      const waiting = pending.current.get(id);
      if (waiting) clearTimeout(waiting.timer);
      pending.current.delete(id);
      let existed = !!waiting;
      try {
        const key = localKey(userId, family, id);
        existed = existed || localStorage.getItem(key) !== null;
        localStorage.removeItem(key);
      } catch {
        existed = true;
      }
      const listed = qc.getQueryData<ProjectStateItem[]>(queryKey);
      existed = existed || !!listed?.some((i) => i.key === stateKey(family, id));
      if (listed) qc.setQueryData(queryKey, listed.filter((i) => i.key !== stateKey(family, id)));
      if (existed) projectStateApi.remove(projectId, stateKey(family, id)).catch(() => undefined);
    },
    [userId, family, projectId, qc, queryKey],
  );

  const otherTab = useRef(onOtherTab);
  otherTab.current = onOtherTab;
  useEffect(() => {
    if (!on || !userId || !family) return;
    const key = localKey(userId, family, specId);
    // Fired only by other tabs.
    const onStorage = (e: StorageEvent) => {
      if (e.key === key) {
        setStamp((n) => n + 1);
        otherTab.current?.();
      }
    };
    window.addEventListener('storage', onStorage);
    return () => window.removeEventListener('storage', onStorage);
  }, [on, userId, family, specId]);

  // Leaving the editor (or hiding the tab, or signing out) sends what is waiting.
  useEffect(() => {
    const waiting = pending.current;
    const flush = () =>
      Promise.all(
        [...waiting].map(([id, { draft, timer }]) => {
          clearTimeout(timer);
          waiting.delete(id);
          return send(draft);
        }),
      );
    const off = beforeSignOut(flush);
    const onHide = () => {
      if (document.visibilityState === 'hidden') void flush();
    };
    document.addEventListener('visibilitychange', onHide);
    return () => {
      document.removeEventListener('visibilitychange', onHide);
      off();
      void flush();
    };
  }, [send]);

  const { current, other } = useMemo(() => {
    if (!on || !userId || !family) return { current: null, other: null };
    const newest = new Map<string, PipelineDraft>();
    const all = [
      ...localDrafts(userId, family),
      ...(remote.data ?? []).map((i) => parseDraft(i.value)),
    ];
    for (const d of all) {
      if (d && (newest.get(d.specId)?.at ?? -1) < d.at) newest.set(d.specId, d);
    }
    const others = [...newest.values()]
      .filter((d) => d.specId !== specId)
      .sort((a, b) => b.at - a.at);
    return { current: newest.get(specId) ?? null, other: others[0] ?? null };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [on, userId, family, specId, remote.data, stamp]);

  return { state, current, other, settled: !on || remote.isFetched, save, clear };
}
