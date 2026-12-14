import { beforeEach, describe, expect, it } from 'vitest';
import { loadRecents, pushRecent, type Recent } from './entityRecents';

const hit = (id: string): Recent => ({ kind: 'run', id, label: `run ${id}`, url: `/runs/${id}`, group: 'ml' });

describe('entity recents', () => {
  beforeEach(() => window.localStorage.clear());

  it('keeps the newest first and without duplicates', () => {
    pushRecent('w1', hit('a'));
    pushRecent('w1', hit('b'));
    const next = pushRecent('w1', hit('a'));
    expect(next.map((r) => r.id)).toEqual(['a', 'b']);
    expect(loadRecents('w1').map((r) => r.id)).toEqual(['a', 'b']);
  });

  it('caps the list and separates workspaces', () => {
    for (let i = 0; i < 12; i++) pushRecent('w1', hit(String(i)));
    expect(loadRecents('w1')).toHaveLength(8);
    expect(loadRecents('w1')[0]!.id).toBe('11');
    expect(loadRecents('w2')).toEqual([]);
  });

  it('survives corrupt storage', () => {
    window.localStorage.setItem('pycaret.entityRecents.w1', '{not json');
    expect(loadRecents('w1')).toEqual([]);
    window.localStorage.setItem('pycaret.entityRecents.w1', JSON.stringify([{ nope: 1 }, hit('ok')]));
    expect(loadRecents('w1').map((r) => r.id)).toEqual(['ok']);
  });
});
