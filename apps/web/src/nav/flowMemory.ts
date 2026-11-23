/**
 * Flow memory: what the person was last on in each step of a project's flow
 * bar, and how they left it (the URL holds tab, sort, picks, filters, page).
 *
 * Pure functions plus a small store kept per user and project: in memory for
 * this tab, `sessionStorage` for a reload, `localStorage` as the seed of a new
 * tab. Every storage access may fail; that only means "no memory".
 *
 * Runs are shared by two steps. The run the person was last on (`run`) is the
 * one Train and Results talk about, and each run keeps its own two URLs, so
 * going back and forth between Train and Results of a run loses nothing.
 */
import { useSyncExternalStore } from 'react';
import { flowHrefs, type FlowStepKey, type FlowTargets } from '@/components/flowSteps';

/** A page of a step. The ids say which thing it shows, to check it still exists. */
export interface FlowPage {
  url: string;
  at: number;
  /** Dataset or deployment on the page. */
  id?: string;
  /** Pipeline editor: its family (versions share it) and its experiment. */
  family?: string;
  experimentId?: string;
}

/** Where the person was in one run. */
export interface FlowRunPages {
  at: number;
  /** Training view (`?tab=log`). */
  train?: string;
  /** Last results page: leaderboard, compare, a model, the model card. */
  results?: string;
  /** Last results tab of the run page itself (no model open). */
  board?: string;
}

export interface FlowMemory {
  v: 1;
  steps: Partial<Record<FlowStepKey, FlowPage>>;
  /** Run the person was last on (training or results), or started. */
  run?: { id: string; at: number };
  /** Run whose results the person was last on. */
  resultsRun?: { id: string; at: number };
  runs: Record<string, FlowRunPages>;
}

export const EMPTY_FLOW_MEMORY: FlowMemory = { v: 1, steps: {}, runs: {} };

/** Runs remembered per project (newest visits win). */
export const MAX_FLOW_RUNS = 20;
/** Longer URLs are not worth keeping. */
const MAX_URL = 2000;

/** Params that are one-off commands, not state. */
const TRANSIENT_PARAMS = ['log'];

function cleanUrl(pathname: string, search: string, defaults?: Record<string, string>): string {
  const params = new URLSearchParams(search);
  for (const p of TRANSIENT_PARAMS) params.delete(p);
  for (const [k, v] of Object.entries(defaults ?? {})) if (!params.get(k)) params.set(k, v);
  const qs = params.toString();
  return qs ? `${pathname}?${qs}` : pathname;
}

export interface FlowVisit {
  routeId: string;
  /** Step the page belongs to (`currentFlowStep`). */
  step: FlowStepKey | null;
  pathname: string;
  search: string;
  runId?: string;
  datasetId?: string;
  deploymentId?: string;
  family?: string;
  experimentId?: string;
  at: number;
}

const RUN_ROUTES = new Set(['project.run', 'project.runModelCard', 'project.trial']);

function newestRuns(runs: Record<string, FlowRunPages>): Record<string, FlowRunPages> {
  return Object.fromEntries(
    Object.entries(runs)
      .sort(([, a], [, b]) => b.at - a.at)
      .slice(0, MAX_FLOW_RUNS),
  );
}

function withRun(mem: FlowMemory, id: string, at: number, patch: Partial<FlowRunPages>): FlowMemory {
  return {
    ...mem,
    runs: newestRuns({ ...mem.runs, [id]: { ...mem.runs[id], ...patch, at } }),
    run: { id, at },
  };
}

/** The memory after looking at a page (the same object when there is nothing to keep). */
export function recordVisit(mem: FlowMemory, v: FlowVisit): FlowMemory {
  if (!v.step || v.pathname.length + v.search.length > MAX_URL) return mem;
  if (RUN_ROUTES.has(v.routeId)) {
    if (!v.runId) return mem;
    const onRunPage = v.routeId === 'project.run';
    // The tab is always written out: without it the page picks one by status.
    if (onRunPage && v.step === 'train') {
      return withRun(mem, v.runId, v.at, { train: cleanUrl(v.pathname, v.search, { tab: 'log' }) });
    }
    const results = cleanUrl(v.pathname, v.search, onRunPage ? { tab: 'leaderboard' } : undefined);
    const next = withRun(mem, v.runId, v.at, onRunPage ? { results, board: results } : { results });
    return { ...next, resultsRun: { id: v.runId, at: v.at } };
  }
  // The model registry sits next to the flow: Results stays on the run.
  if (v.step === 'compare') return mem;
  const page: FlowPage = {
    url: cleanUrl(v.pathname, v.search),
    at: v.at,
    ...(v.datasetId || v.deploymentId ? { id: v.datasetId ?? v.deploymentId } : {}),
    ...(v.family ? { family: v.family } : {}),
    ...(v.experimentId ? { experimentId: v.experimentId } : {}),
  };
  return { ...mem, steps: { ...mem.steps, [v.step]: page } };
}

/** A run the person has just started: Train and Results move to it. */
export function recordRunStarted(mem: FlowMemory, runId: string, at: number): FlowMemory {
  return withRun(mem, runId, at, {});
}

/** Drops a page that is gone or can no longer be opened. */
export function forgetPath(mem: FlowMemory, pathname: string): FlowMemory {
  const here = (url: string | undefined) => url?.split('?')[0] === pathname;
  const runId = /^\/runs\/([^/]+)$/.exec(pathname)?.[1];
  const out: FlowMemory = {
    v: 1,
    steps: Object.fromEntries(Object.entries(mem.steps).filter(([, p]) => !here(p.url))),
    runs: Object.fromEntries(
      Object.entries(mem.runs)
        .filter(([id]) => id !== runId)
        .map(([id, p]) => {
          if (!here(p.results)) return [id, p];
          const rest = { ...p };
          delete rest.results;
          return [id, rest.board ? { ...rest, results: rest.board } : rest];
        }),
    ),
  };
  if (mem.run && mem.run.id !== runId) out.run = mem.run;
  if (mem.resultsRun && mem.resultsRun.id !== runId) out.resultsRun = mem.resultsRun;
  return out;
}

function newer<T extends { at: number }>(a: T | undefined, b: T | undefined): T | undefined {
  if (!a || !b) return a ?? b;
  return b.at > a.at ? b : a;
}

/** Two memories of the same project (this tab, another device): the newest of each thing. */
export function mergeFlowMemory(a: FlowMemory, b: FlowMemory): FlowMemory {
  const steps: FlowMemory['steps'] = { ...a.steps };
  for (const k of STEP_KEYS) {
    const p = newer(a.steps[k], b.steps[k]);
    if (p) steps[k] = p;
  }
  const runs = { ...a.runs };
  for (const [id, p] of Object.entries(b.runs)) runs[id] = newer(runs[id], p) ?? p;
  const out: FlowMemory = { v: 1, steps, runs: newestRuns(runs) };
  const run = newer(a.run, b.run);
  const resultsRun = newer(a.resultsRun, b.resultsRun);
  if (run) out.run = run;
  if (resultsRun) out.resultsRun = resultsRun;
  return out;
}

const isRecord = (v: unknown): v is Record<string, unknown> =>
  typeof v === 'object' && v !== null && !Array.isArray(v);
/** Only in-app paths: what is read back may come from another device. */
const isPath = (v: unknown): v is string =>
  typeof v === 'string' && v.length <= MAX_URL * 2 && /^\/(?!\/)/.test(v) && !v.includes('\\');
const isTime = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v);
const STEP_KEYS: readonly FlowStepKey[] = ['data', 'pipeline', 'train', 'compare', 'deploy', 'monitor'];

/** Whatever was stored, as a valid memory (bad parts are dropped). */
export function parseFlowMemory(raw: unknown): FlowMemory {
  if (!isRecord(raw) || raw.v !== 1) return EMPTY_FLOW_MEMORY;
  const out: FlowMemory = { v: 1, steps: {}, runs: {} };
  if (isRecord(raw.steps)) {
    for (const key of STEP_KEYS) {
      const p = raw.steps[key];
      if (!isRecord(p) || !isPath(p.url) || !isTime(p.at)) continue;
      const page: FlowPage = { url: p.url, at: p.at };
      for (const f of ['id', 'family', 'experimentId'] as const) {
        const value = p[f];
        if (typeof value === 'string') page[f] = value;
      }
      out.steps[key] = page;
    }
  }
  if (isRecord(raw.runs)) {
    const runs: Record<string, FlowRunPages> = {};
    for (const [id, p] of Object.entries(raw.runs)) {
      if (!isRecord(p) || !isTime(p.at)) continue;
      const pages: FlowRunPages = { at: p.at };
      for (const f of ['train', 'results', 'board'] as const) {
        const value = p[f];
        if (isPath(value)) pages[f] = value;
      }
      runs[id] = pages;
    }
    out.runs = newestRuns(runs);
  }
  for (const f of ['run', 'resultsRun'] as const) {
    const r = raw[f];
    if (isRecord(r) && typeof r.id === 'string' && isTime(r.at)) out[f] = { id: r.id, at: r.at };
  }
  return out;
}

// ---------------------------------------------------------------------------
// Where each step leads
// ---------------------------------------------------------------------------

/** What is known to exist; `undefined` = not known yet (then the memory is trusted). */
export interface FlowExisting {
  families?: ReadonlySet<string>;
  datasets?: ReadonlySet<string>;
  deployments?: ReadonlySet<string>;
  /** False only when the run is known to be gone or not visible. */
  runExists: (runId: string) => boolean;
}

export interface FlowHere {
  step: FlowStepKey | null;
  /** Run on screen (run, model card, model pages). */
  runId?: string | null;
  /** Experiment of the run on screen: its pipeline. */
  runExperimentId?: string | null;
  /** Pipeline version of the run on screen. */
  runSpecId?: string | null;
}

/** Run Train and Results lead to from here, or `null` when none is remembered. */
export function focusRun(mem: FlowMemory, existing: FlowExisting, here?: FlowHere): string | null {
  for (const id of [here?.runId, mem.run?.id, mem.resultsRun?.id]) {
    if (id && existing.runExists(id)) return id;
  }
  const seen = Object.entries(mem.runs).sort(([, a], [, b]) => b.at - a.at);
  return seen.find(([id]) => existing.runExists(id))?.[0] ?? null;
}

/** Results of the run the person was on before this one, or `null`. */
export function previousResultsUrl(mem: FlowMemory, runId: string): string | null {
  const seen = Object.entries(mem.runs)
    .filter(([id, p]) => id !== runId && !!p.results)
    .sort(([, a], [, b]) => b.at - a.at);
  return seen[0]?.[1].results ?? null;
}

/** URL of a run's results as the person left them. */
export function runResultsUrl(mem: FlowMemory, runId: string): string {
  return mem.runs[runId]?.results ?? `/runs/${runId}?tab=leaderboard`;
}

/**
 * Where each step leads: back to the thing the person was last on, exactly as
 * they left it; else the newest one; else the list, whose empty state says
 * what to do. Clicking the step one is already in goes up to its list.
 */
export function resolveFlowHrefs(
  mem: FlowMemory,
  targets: FlowTargets,
  existing: FlowExisting,
  here: FlowHere,
): Record<FlowStepKey, string> {
  const out = flowHrefs(targets);
  const lists = flowHrefs({ wsId: targets.wsId, projectId: targets.projectId });
  const known = (set: ReadonlySet<string> | undefined, id: string | undefined) =>
    !id || !set || set.has(id);

  const { data, deploy, monitor, pipeline, train } = mem.steps;
  if (data && known(existing.datasets, data.id)) out.data = data.url;
  if (deploy) out.deploy = deploy.url;
  if (monitor && known(existing.deployments, monitor.id)) out.monitor = monitor.url;

  const kept = pipeline && known(existing.families, pipeline.family) ? pipeline : undefined;
  // Looking at a run of another pipeline: Pipeline means that run's.
  if (here.runSpecId && (!kept?.experimentId || kept.experimentId !== here.runExperimentId)) {
    out.pipeline = `${lists.pipeline}/${here.runSpecId}`;
  } else if (kept) out.pipeline = kept.url;

  const focus = focusRun(mem, existing, here);
  if (focus) {
    const onIt = here.runId === focus;
    const focusAt = onIt ? Infinity : (mem.runs[focus]?.at ?? 0);
    out.train =
      train && train.at > focusAt ? train.url : (mem.runs[focus]?.train ?? `/runs/${focus}?tab=log`);
    out.compare = runResultsUrl(mem, focus);
  } else if (train) out.train = train.url;

  if (here.step === 'compare') {
    // On a model: up to its run's leaderboard, as it was left.
    if (here.runId) out.compare = mem.runs[here.runId]?.board ?? `/runs/${here.runId}?tab=leaderboard`;
  } else if (here.step) {
    out[here.step] = lists[here.step];
  }
  return out;
}

// ---------------------------------------------------------------------------
// Store
// ---------------------------------------------------------------------------

const PREFIX = 'mlflow.flow.v1:';
const keyOf = (userId: string, projectId: string) => `${PREFIX}${userId}:${projectId}`;

const memories = new Map<string, FlowMemory>();
const listeners = new Set<() => void>();

/** Told about every local change (the server sync plugs in here). */
export type FlowChangeHandler = (userId: string, projectId: string, mem: FlowMemory) => void;
let onChange: FlowChangeHandler | null = null;
export function setFlowChangeHandler(handler: FlowChangeHandler | null): void {
  onChange = handler;
}

const AREAS = ['sessionStorage', 'localStorage'] as const;

function load(key: string): FlowMemory {
  for (const area of AREAS) {
    try {
      const raw = window[area].getItem(key);
      if (raw) return parseFlowMemory(JSON.parse(raw));
    } catch {
      /* blocked or corrupt: try the next one */
    }
  }
  return EMPTY_FLOW_MEMORY;
}

export function readFlowMemory(userId: string | null | undefined, projectId: string): FlowMemory {
  if (!userId || !projectId) return EMPTY_FLOW_MEMORY;
  const key = keyOf(userId, projectId);
  let mem = memories.get(key);
  if (!mem) {
    mem = load(key);
    memories.set(key, mem);
  }
  return mem;
}

function store(key: string, mem: FlowMemory): void {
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

/** Is Train's newest thing a page (the runs list) or a run? */
const trainPageFirst = (m: FlowMemory) => (m.steps.train?.at ?? 0) > (m.run?.at ?? 0);

/** Only the times differ: nothing worth writing again. */
function sameContent(a: FlowMemory, b: FlowMemory): boolean {
  const strip = (m: FlowMemory) =>
    JSON.stringify(
      { ...m, runs: Object.entries(m.runs).sort(([x], [y]) => x.localeCompare(y)) },
      (k, v: unknown) => (k === 'at' ? undefined : v),
    );
  return strip(a) === strip(b) && trainPageFirst(a) === trainPageFirst(b);
}

export function updateFlowMemory(
  userId: string | null | undefined,
  projectId: string,
  change: (mem: FlowMemory) => FlowMemory,
): void {
  if (!userId || !projectId) return;
  const before = readFlowMemory(userId, projectId);
  const after = change(before);
  if (after === before || sameContent(before, after)) return;
  store(keyOf(userId, projectId), after);
  onChange?.(userId, projectId, after);
}

/** Adds what another device stored (it is not sent back). */
export function mergeIntoFlowMemory(userId: string, projectId: string, other: FlowMemory): void {
  const before = readFlowMemory(userId, projectId);
  const after = mergeFlowMemory(before, other);
  if (JSON.stringify(after) !== JSON.stringify(before)) store(keyOf(userId, projectId), after);
}

/** A page that could not be opened (404 / 403): no project remembers it any more. */
export function forgetEverywhere(userId: string | null | undefined, pathname: string): void {
  if (!userId) return;
  const prefix = `${PREFIX}${userId}:`;
  for (const key of [...memories.keys()]) {
    if (key.startsWith(prefix)) {
      updateFlowMemory(userId, key.slice(prefix.length), (m) => forgetPath(m, pathname));
    }
  }
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function useFlowMemory(userId: string | null | undefined, projectId: string): FlowMemory {
  return useSyncExternalStore(subscribe, () => readFlowMemory(userId, projectId));
}

/** Tests: forget what this tab holds in memory (storage stays). */
export function resetFlowMemory(): void {
  memories.clear();
  onChange = null;
}
