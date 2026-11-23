/**
 * Where a person left each pipeline: the step that was open and everything in
 * its URL (open transformation, run, tab, sort, picks, model...). Opening the
 * pipeline again returns there.
 *
 * Pure functions plus a small store kept per user and project: in memory,
 * `sessionStorage` for a reload, `localStorage` as the seed of a new tab, and
 * the server through `usePipelinePlacesSync`. Storage that fails only means
 * "no memory".
 */
import { useSyncExternalStore } from 'react';

export interface PipelinePlace {
  /** Query string of the pipeline page, without `?`. */
  search: string;
  at: number;
}

export interface PipelinePlaces {
  v: 1;
  /** By pipeline family (its versions share it). */
  places: Record<string, PipelinePlace>;
}

export const EMPTY_PLACES: PipelinePlaces = { v: 1, places: {} };
/** Pipelines remembered per project (newest visits win). */
export const MAX_PLACES = 40;
const MAX_SEARCH = 2000;
/** One-off commands, not state. */
const TRANSIENT = ['log'];

function newest(places: Record<string, PipelinePlace>): Record<string, PipelinePlace> {
  return Object.fromEntries(
    Object.entries(places)
      .sort(([, a], [, b]) => b.at - a.at)
      .slice(0, MAX_PLACES),
  );
}

export function recordPlace(mem: PipelinePlaces, family: string, search: string, at: number): PipelinePlaces {
  const params = new URLSearchParams(search);
  for (const p of TRANSIENT) params.delete(p);
  const clean = params.toString();
  if (clean.length > MAX_SEARCH || mem.places[family]?.search === clean) return mem;
  return { v: 1, places: newest({ ...mem.places, [family]: { search: clean, at } }) };
}

/** Two memories of the same project (this tab, another device): the newest of each. */
export function mergePlaces(a: PipelinePlaces, b: PipelinePlaces): PipelinePlaces {
  const places = { ...a.places };
  for (const [family, p] of Object.entries(b.places)) {
    const mine = places[family];
    if (!mine || p.at > mine.at) places[family] = p;
  }
  return { v: 1, places: newest(places) };
}

const isRecord = (v: unknown): v is Record<string, unknown> =>
  typeof v === 'object' && v !== null && !Array.isArray(v);

/** Whatever was stored, as a valid memory (bad parts are dropped). */
export function parsePlaces(raw: unknown): PipelinePlaces {
  if (!isRecord(raw) || raw.v !== 1 || !isRecord(raw.places)) return EMPTY_PLACES;
  const places: Record<string, PipelinePlace> = {};
  for (const [family, p] of Object.entries(raw.places)) {
    if (!isRecord(p) || typeof p.search !== 'string' || p.search.length > MAX_SEARCH) continue;
    if (typeof p.at !== 'number' || !Number.isFinite(p.at)) continue;
    places[family] = { search: new URLSearchParams(p.search).toString(), at: p.at };
  }
  return { v: 1, places: newest(places) };
}

// ---------------------------------------------------------------------------
// Store
// ---------------------------------------------------------------------------

const PREFIX = 'mlflow.pipelines.v1:';
const AREAS = ['sessionStorage', 'localStorage'] as const;
const keyOf = (userId: string, projectId: string) => `${PREFIX}${userId}:${projectId}`;

const memories = new Map<string, PipelinePlaces>();
const listeners = new Set<() => void>();

/** Told about every local change (the server sync plugs in here). */
export type PlacesChangeHandler = (userId: string, projectId: string) => void;
let onChange: PlacesChangeHandler | null = null;
export function setPlacesChangeHandler(handler: PlacesChangeHandler | null): void {
  onChange = handler;
}

function load(key: string): PipelinePlaces {
  for (const area of AREAS) {
    try {
      const raw = window[area].getItem(key);
      if (raw) return parsePlaces(JSON.parse(raw));
    } catch {
      /* blocked or corrupt: try the next one */
    }
  }
  return EMPTY_PLACES;
}

export function readPlaces(userId: string | null | undefined, projectId: string): PipelinePlaces {
  if (!userId || !projectId) return EMPTY_PLACES;
  const key = keyOf(userId, projectId);
  let mem = memories.get(key);
  if (!mem) {
    mem = load(key);
    memories.set(key, mem);
  }
  return mem;
}

function store(key: string, mem: PipelinePlaces): void {
  memories.set(key, mem);
  const raw = JSON.stringify(mem);
  for (const area of AREAS) {
    try {
      window[area].setItem(key, raw);
    } catch {
      /* best effort */
    }
  }
  for (const l of listeners) l();
}

/** Remembers how a pipeline looks now. */
export function rememberPlace(
  userId: string | null | undefined,
  projectId: string,
  family: string,
  search: string,
): void {
  if (!userId || !projectId) return;
  const before = readPlaces(userId, projectId);
  const after = recordPlace(before, family, search, Date.now());
  if (after === before) return;
  store(keyOf(userId, projectId), after);
  onChange?.(userId, projectId);
}

/** Adds what another device stored (it is not sent back). */
export function mergeIntoPlaces(userId: string, projectId: string, other: PipelinePlaces): void {
  const before = readPlaces(userId, projectId);
  const after = mergePlaces(before, other);
  if (JSON.stringify(after) !== JSON.stringify(before)) store(keyOf(userId, projectId), after);
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function usePlaces(userId: string | null | undefined, projectId: string): PipelinePlaces {
  return useSyncExternalStore(subscribe, () => readPlaces(userId, projectId));
}

/** Sign-out: nothing of the previous person stays in this tab. */
export function forgetPlacesInMemory(): void {
  memories.clear();
}

/** Tests: forget what this tab holds in memory (storage stays). */
export function resetPlaces(): void {
  memories.clear();
  onChange = null;
}
