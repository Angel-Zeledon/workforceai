import { beforeEach, describe, expect, it, vi } from 'vitest';
import {
  EMPTY_FLOW_MEMORY,
  MAX_FLOW_RUNS,
  forgetEverywhere,
  forgetPath,
  mergeFlowMemory,
  mergeIntoFlowMemory,
  parseFlowMemory,
  readFlowMemory,
  recordRunStarted,
  recordVisit,
  resetFlowMemory,
  resolveFlowHrefs,
  setFlowChangeHandler,
  updateFlowMemory,
  type FlowExisting,
  type FlowHere,
  type FlowMemory,
  type FlowVisit,
} from '@/nav/flowMemory';

let clock = 0;
const visit = (mem: FlowMemory, v: Omit<FlowVisit, 'at' | 'search'> & { search?: string }) =>
  recordVisit(mem, { search: '', at: ++clock, ...v });
const results = (mem: FlowMemory, runId: string, search = '?tab=leaderboard') =>
  visit(mem, { routeId: 'project.run', step: 'compare', pathname: `/runs/${runId}`, search, runId });
const training = (mem: FlowMemory, runId: string, search = '?tab=log') =>
  visit(mem, { routeId: 'project.run', step: 'train', pathname: `/runs/${runId}`, search, runId });
const page = (
  mem: FlowMemory,
  step: 'data' | 'pipeline' | 'train' | 'deploy' | 'monitor',
  url: string,
  extra: Partial<FlowVisit> = {},
) =>
  visit(mem, {
    routeId: `x.${step}`,
    step,
    pathname: url.split('?')[0]!,
    search: url.includes('?') ? `?${url.split('?')[1]}` : '',
    ...extra,
  });

const T = { wsId: 'w', projectId: 'p' };
const all: FlowExisting = { runExists: () => true };
const hrefs = (mem: FlowMemory, here: FlowHere = { step: null }, existing = all, targets = {}) =>
  resolveFlowHrefs(mem, { ...T, ...targets }, existing, here);

beforeEach(() => {
  clock = 0;
  sessionStorage.clear();
  localStorage.clear();
  resetFlowMemory();
});

describe('Train and Results of the same run', () => {
  it('goes to Train and back to exactly the Results that were left', () => {
    const left = '?tab=compare&a=t1&b=t2&sort=-AUC&page=1';
    let mem = results(EMPTY_FLOW_MEMORY, 'r1', left);
    const onResults: FlowHere = { step: 'compare', runId: 'r1' };
    expect(hrefs(mem, onResults, all, { inFlightRunId: 'r9', resultRunId: 'r8' }).train).toBe('/runs/r1?tab=log');
    mem = training(mem, 'r1');
    const onTrain: FlowHere = { step: 'train', runId: 'r1' };
    expect(hrefs(mem, onTrain, all, { resultRunId: 'r8' }).compare).toBe(`/runs/r1${left}`);
  });

  it('still leads to that run from every other step', () => {
    let mem = results(EMPTY_FLOW_MEMORY, 'r1', '?tab=leaderboard&sort=AUC');
    mem = page(mem, 'data', '/workspaces/w/datasets/d1/profile?project=p&tab=columns', { datasetId: 'd1' });
    const h = hrefs(mem, { step: 'data' }, all, { resultRunId: 'newest', inFlightRunId: 'other' });
    expect(h.compare).toBe('/runs/r1?tab=leaderboard&sort=AUC');
    expect(h.train).toBe('/runs/r1?tab=log');
  });

  it('remembers a model page as Results; Results from there goes up to the board as it was left', () => {
    let mem = results(EMPTY_FLOW_MEMORY, 'r1', '?tab=leaderboard&sort=-F1');
    mem = visit(mem, {
      routeId: 'project.trial',
      step: 'compare',
      pathname: '/runs/r1/trials/t7',
      search: '?tab=plots',
      runId: 'r1',
    });
    expect(hrefs(mem, { step: 'pipeline' }).compare).toBe('/runs/r1/trials/t7?tab=plots');
    expect(hrefs(mem, { step: 'compare', runId: 'r1' }).compare).toBe('/runs/r1?tab=leaderboard&sort=-F1');
  });

  it('writes the tab out, so a run that finishes meanwhile still opens the same view', () => {
    const mem = training(EMPTY_FLOW_MEMORY, 'r1', '?log=1');
    expect(hrefs(mem).train).toBe('/runs/r1?tab=log');
  });

  it('a running or failed run opens its own results (the page explains them)', () => {
    const mem = training(results(EMPTY_FLOW_MEMORY, 'old'), 'failed');
    expect(hrefs(mem, { step: 'train', runId: 'failed' }).compare).toBe('/runs/failed?tab=leaderboard');
    expect(mem.resultsRun?.id).toBe('old');
  });

  it('a run just started becomes the one Train and Results talk about', () => {
    const mem = recordRunStarted(results(EMPTY_FLOW_MEMORY, 'r1'), 'r2', ++clock);
    expect(hrefs(mem).train).toBe('/runs/r2?tab=log');
    expect(hrefs(mem).compare).toBe('/runs/r2?tab=leaderboard');
  });

  it('a run another person starts does not move you', () => {
    const mem = results(EMPTY_FLOW_MEMORY, 'r1');
    expect(hrefs(mem, { step: 'deploy' }, all, { inFlightRunId: 'theirs' }).train).toBe('/runs/r1?tab=log');
  });

  it('Train is the runs list again when that was the last thing there', () => {
    let mem = results(EMPTY_FLOW_MEMORY, 'r1');
    mem = page(mem, 'train', '/workspaces/w/projects/p/runs?status=failed&page=2');
    expect(hrefs(mem, { step: 'data' }).train).toBe('/workspaces/w/projects/p/runs?status=failed&page=2');
    expect(hrefs(mem, { step: 'data' }).compare).toBe('/runs/r1?tab=leaderboard');
    // ...but on a run, Train is that run's training.
    mem = results(mem, 'r1');
    expect(hrefs(mem, { step: 'compare', runId: 'r1' }).train).toBe('/runs/r1?tab=log');
  });
});

describe('every other step', () => {
  const editor = '/workspaces/w/projects/p/pipeline-studio/s1?stage=models';

  it('returns to the exact page', () => {
    let mem = page(EMPTY_FLOW_MEMORY, 'pipeline', editor, { family: 'f1', experimentId: 'e1' });
    mem = page(mem, 'data', '/workspaces/w/datasets/d1?project=p&version=v2', { datasetId: 'd1' });
    mem = page(mem, 'deploy', '/workspaces/w/deployments?project=p&q=iris');
    mem = page(mem, 'monitor', '/deployments/x1?tab=monitoring', { deploymentId: 'x1' });
    const h = hrefs(mem, { step: null }, all, { pipelineId: 'newest', deploymentId: 'newest' });
    expect(h.pipeline).toBe(editor);
    expect(h.data).toBe('/workspaces/w/datasets/d1?project=p&version=v2');
    expect(h.deploy).toBe('/workspaces/w/deployments?project=p&q=iris');
    expect(h.monitor).toBe('/deployments/x1?tab=monitoring');
  });

  it('keeps the pipeline on a run trained from any version of it, else opens that run’s pipeline', () => {
    const mem = page(EMPTY_FLOW_MEMORY, 'pipeline', editor, { family: 'f1', experimentId: 'e1' });
    const run = { step: 'compare' as const, runId: 'r1' };
    expect(hrefs(mem, { ...run, runExperimentId: 'e1', runSpecId: 's0' }).pipeline).toBe(editor);
    expect(hrefs(mem, { ...run, runExperimentId: 'e2', runSpecId: 's9' }).pipeline).toBe(
      '/workspaces/w/projects/p/pipeline-studio/s9',
    );
  });

  it('clicking the step one is in goes up to its list', () => {
    let mem = page(EMPTY_FLOW_MEMORY, 'pipeline', editor, { family: 'f1' });
    mem = page(mem, 'data', '/workspaces/w/datasets/d1?project=p', { datasetId: 'd1' });
    expect(hrefs(mem, { step: 'pipeline' }).pipeline).toBe('/workspaces/w/projects/p/pipeline-studio');
    expect(hrefs(mem, { step: 'data' }).data).toBe('/workspaces/w/datasets?project=p');
  });
});

describe('what no longer exists', () => {
  it('falls back to the newest valid thing, then to the list', () => {
    let mem = page(EMPTY_FLOW_MEMORY, 'pipeline', '/x/s1', { family: 'f1' });
    mem = page(mem, 'data', '/x/d1', { datasetId: 'd1' });
    mem = page(mem, 'monitor', '/deployments/x1', { deploymentId: 'x1' });
    mem = results(mem, 'r1');
    const gone: FlowExisting = {
      families: new Set(['f2']),
      datasets: new Set(['d2']),
      deployments: new Set(),
      runExists: () => false,
    };
    const h = hrefs(mem, { step: null }, gone, { pipelineId: 's2', resultRunId: 'r2', newestRunId: 'r2' });
    expect(h.pipeline).toBe('/workspaces/w/projects/p/pipeline-studio/s2');
    expect(h.data).toBe('/workspaces/w/datasets?project=p');
    expect(h.compare).toBe('/runs/r2?tab=leaderboard');
    expect(h.train).toBe('/runs/r2?tab=log');
    expect(h.monitor).toBe('/workspaces/w/deployments?project=p&tab=health');
    expect(hrefs(mem, { step: null }, gone).compare).toBe('/workspaces/w/projects/p/runs');
  });

  it('a deleted run gives way to the one seen before it', () => {
    const mem = results(results(EMPTY_FLOW_MEMORY, 'r1', '?tab=compare'), 'r2');
    const h = hrefs(mem, { step: null }, { runExists: (id) => id !== 'r2' });
    expect(h.compare).toBe('/runs/r1?tab=compare');
  });

  it('trusts the memory while the lists are loading', () => {
    const mem = page(EMPTY_FLOW_MEMORY, 'data', '/x/d1', { datasetId: 'd1' });
    expect(hrefs(mem).data).toBe('/x/d1');
  });

  it('without memory, Results is the newest run even when it failed', () => {
    expect(hrefs(EMPTY_FLOW_MEMORY, { step: null }, all, { newestRunId: 'r1' }).compare).toBe(
      '/runs/r1?tab=leaderboard',
    );
  });

  it('forgets a page that could not be opened', () => {
    let mem = results(EMPTY_FLOW_MEMORY, 'r1');
    mem = visit(mem, { routeId: 'project.trial', step: 'compare', pathname: '/runs/r1/trials/t1', runId: 'r1' });
    expect(forgetPath(mem, '/runs/r1/trials/t1').runs.r1?.results).toBe('/runs/r1?tab=leaderboard');
    const none = forgetPath(mem, '/runs/r1');
    expect(none.run).toBeUndefined();
    expect(none.runs).toEqual({});
  });
});

describe('stored memory', () => {
  it('survives a reload and is kept per user and project', () => {
    updateFlowMemory('u1', 'p', (m) => results(m, 'r1'));
    resetFlowMemory();
    expect(readFlowMemory('u1', 'p').run?.id).toBe('r1');
    expect(readFlowMemory('u2', 'p')).toEqual(EMPTY_FLOW_MEMORY);
    expect(readFlowMemory('u1', 'other')).toEqual(EMPTY_FLOW_MEMORY);
  });

  it('tells the sync about changes, not about seeing the same page again', () => {
    const seen = vi.fn();
    setFlowChangeHandler(seen);
    updateFlowMemory('u1', 'p', (m) => results(m, 'r1'));
    updateFlowMemory('u1', 'p', (m) => results(m, 'r1'));
    expect(seen).toHaveBeenCalledTimes(1);
  });

  it('merges another device: the newest of each thing, without echoing it', () => {
    const seen = vi.fn();
    setFlowChangeHandler(seen);
    const here = results(EMPTY_FLOW_MEMORY, 'r1');
    updateFlowMemory('u1', 'p', () => here);
    const there = page(results(EMPTY_FLOW_MEMORY, 'r2'), 'data', '/x/d2');
    mergeIntoFlowMemory('u1', 'p', there);
    const mem = readFlowMemory('u1', 'p');
    expect(mem.run?.id).toBe('r2');
    expect(Object.keys(mem.runs).sort()).toEqual(['r1', 'r2']);
    expect(mem.steps.data?.url).toBe('/x/d2');
    expect(seen).toHaveBeenCalledTimes(1);
    expect(mergeFlowMemory(there, here).run?.id).toBe('r2');
  });

  it('keeps a bounded number of runs', () => {
    let mem = EMPTY_FLOW_MEMORY;
    for (let i = 0; i < MAX_FLOW_RUNS + 5; i++) mem = results(mem, `r${i}`);
    expect(Object.keys(mem.runs)).toHaveLength(MAX_FLOW_RUNS);
    expect(mem.runs.r0).toBeUndefined();
  });

  it('drops anything that is not an in-app path or not well formed', () => {
    const mem = parseFlowMemory({
      v: 1,
      steps: {
        data: { url: 'https://evil.test', at: 1 },
        deploy: { url: '//evil.test', at: 1 },
        pipeline: { url: '/ok', at: 2, family: 'f', id: 3 },
        nope: { url: '/x', at: 1 },
      },
      run: { id: 5, at: 1 },
      runs: { r1: { at: 1, train: 'javascript:x', results: '/runs/r1' }, r2: 'x' },
    });
    expect(mem).toEqual({
      v: 1,
      steps: { pipeline: { url: '/ok', at: 2, family: 'f' } },
      runs: { r1: { at: 1, results: '/runs/r1' } },
    });
    expect(parseFlowMemory('x')).toEqual(EMPTY_FLOW_MEMORY);
  });

  it('forgets a missing page in every project it knows', () => {
    updateFlowMemory('u1', 'p', (m) => results(m, 'r1'));
    forgetEverywhere('u1', '/runs/r1');
    expect(readFlowMemory('u1', 'p').run).toBeUndefined();
  });
});
