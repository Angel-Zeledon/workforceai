import { beforeEach, describe, expect, it, vi } from 'vitest';
import {
  EMPTY_PLACES,
  MAX_PLACES,
  mergePlaces,
  parsePlaces,
  readPlaces,
  recordPlace,
  rememberPlace,
  resetPlaces,
  setPlacesChangeHandler,
} from '@/nav/pipelinePlaces';
import { openInPipelineHref, pipelineRunLinks } from '@/nav/runLinks';
import { placeParams, readPlace } from '@/components/stageBar.helpers';

beforeEach(() => {
  sessionStorage.clear();
  localStorage.clear();
  resetPlaces();
});

describe('where each pipeline was left', () => {
  it('is kept per pipeline, without one-off commands', () => {
    const mem = recordPlace(EMPTY_PLACES, 'fam', '?step=results&run=r1&sort=-AUC&log=1', 1);
    expect(mem.places.fam).toEqual({ search: 'step=results&run=r1&sort=-AUC', at: 1 });
    expect(recordPlace(mem, 'fam', 'step=results&run=r1&sort=-AUC', 2)).toBe(mem);
    expect(Object.keys(recordPlace(mem, 'other', 'step=data', 3).places).sort()).toEqual(['fam', 'other']);
  });

  it('survives a reload, per user and project, and tells the sync only about changes', () => {
    const seen = vi.fn();
    setPlacesChangeHandler(seen);
    rememberPlace('u1', 'p', 'fam', 'step=train');
    rememberPlace('u1', 'p', 'fam', 'step=train');
    expect(seen).toHaveBeenCalledTimes(1);
    resetPlaces();
    expect(readPlaces('u1', 'p').places.fam?.search).toBe('step=train');
    expect(readPlaces('u2', 'p')).toEqual(EMPTY_PLACES);
    expect(readPlaces('u1', 'other')).toEqual(EMPTY_PLACES);
  });

  it('merges another device (the newest of each) and stays bounded', () => {
    const a = recordPlace(EMPTY_PLACES, 'fam', 'step=data', 5);
    const b = recordPlace(recordPlace(EMPTY_PLACES, 'fam', 'step=deploy', 9), 'x', 'step=models', 1);
    expect(mergePlaces(a, b).places.fam?.search).toBe('step=deploy');
    expect(mergePlaces(b, a).places.fam?.search).toBe('step=deploy');
    let mem = EMPTY_PLACES;
    for (let i = 0; i < MAX_PLACES + 3; i++) mem = recordPlace(mem, `f${i}`, 'step=data', i);
    expect(Object.keys(mem.places)).toHaveLength(MAX_PLACES);
    expect(mem.places.f0).toBeUndefined();
  });

  it('ignores what is not well formed', () => {
    expect(parsePlaces('x')).toEqual(EMPTY_PLACES);
    expect(
      parsePlaces({ v: 1, places: { ok: { search: 'step=data', at: 1 }, a: 'x', b: { search: 3, at: 1 }, c: { search: 's', at: 'n' } } }),
    ).toEqual({ v: 1, places: { ok: { search: 'step=data', at: 1 } } });
  });
});

describe('steps in the URL', () => {
  const read = (q: string) => readPlace(new URLSearchParams(q));
  it('reads the step, the open transformation, and links made before', () => {
    expect(read('')).toEqual({ stage: 'columns', op: null, explicit: false });
    expect(read('step=results&run=r')).toEqual({ stage: 'results', op: null, explicit: true });
    expect(read('step=columns&op=s1')).toEqual({ stage: 'columns', op: 's1', explicit: true });
    expect(read('stage=columns&step=s1')).toEqual({ stage: 'columns', op: 's1', explicit: true });
    expect(read('stage=review').stage).toBe('train');
    expect(read('step=nope').stage).toBe('columns');
  });
  it('moving to another step keeps the rest', () => {
    expect(placeParams(new URLSearchParams('stage=review&run=r&sort=AUC'), 'results').toString()).toBe(
      'run=r&sort=AUC&step=results',
    );
    expect(placeParams(new URLSearchParams('step=columns&op=s1'), 'columns', 's2').get('op')).toBe('s2');
    expect(placeParams(new URLSearchParams('step=columns&op=s1'), 'models').get('op')).toBeNull();
  });
});

describe('links inside a pipeline', () => {
  const links = pipelineRunLinks(new URLSearchParams('step=results&run=r1&sort=AUC&model=m1&mtab=plots'));
  it('stay in the page; another run starts clean, the same run keeps its view', () => {
    expect(links.results('r1')).toBe('?step=results&run=r1&sort=AUC&tab=leaderboard');
    expect(links.results('r2')).toBe('?step=results&run=r2&tab=leaderboard');
    expect(links.training('r1')).toBe('?step=train&run=r1&sort=AUC');
    expect(links.model('r1', 'm2')).toBe('?step=results&run=r1&sort=AUC&model=m2');
    expect(links.compare('r1', 'a', 'b')).toContain('tab=compare&a=a&b=b');
    expect(links.deployment('d1')).toContain('step=deploy');
  });
  it('a history page opens the run in its pipeline, when it has one', () => {
    const run = { id: 'r1', workspace_id: 'w', project_id: 'p', pipeline_spec_id: 's' };
    expect(openInPipelineHref(run)).toBe('/workspaces/w/projects/p/pipeline-studio/s?step=results&run=r1');
    expect(openInPipelineHref({ ...run, pipeline_spec_id: null })).toBeNull();
  });
});
