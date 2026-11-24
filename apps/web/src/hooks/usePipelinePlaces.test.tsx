import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

vi.mock('@/api/projectState', () => ({ projectStateApi: { get: vi.fn(), put: vi.fn() } }));

import { projectStateApi } from '@/api/projectState';
import { PLACES_SAVE_DELAY_MS, usePipelinePlacesSync } from '@/hooks/usePipelinePlaces';
import { readPlaces, rememberPlace, resetPlaces } from '@/nav/pipelinePlaces';
import { useAuthStore } from '@/state/auth';

const get = vi.mocked(projectStateApi.get);
const put = vi.mocked(projectStateApi.put);
const stored = (value: unknown) => ({ key: 'pipelines', value, updated_at: null });

function Probe() {
  usePipelinePlacesSync('p1');
  return null;
}
const mount = () =>
  render(
    <QueryClientProvider client={new QueryClient()}>
      <Probe />
    </QueryClientProvider>,
  );
const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));
const leave = (family: string, search: string) => act(() => rememberPlace('u1', 'p1', family, search));

beforeEach(() => {
  vi.useFakeTimers();
  sessionStorage.clear();
  localStorage.clear();
  resetPlaces();
  useAuthStore.setState({ user: { id: 'u1' } as never });
  get.mockReset().mockResolvedValue(stored(null));
  put.mockReset().mockResolvedValue(stored({}));
});
afterEach(() => vi.useRealTimers());

const stored1 = (family: string, search: string, at: number) =>
  stored({ v: 1, places: { [family]: { search, at } } });

describe('usePipelinePlacesSync', () => {
  it('brings what another device stored, the newest of each pipeline', async () => {
    rememberPlace('u1', 'p1', 'fam', 'step=columns');
    get.mockResolvedValue(stored1('fam', 'step=results&run=r1', Date.now() + 1000));
    mount();
    await wait(10);
    expect(readPlaces('u1', 'p1').places.fam?.search).toBe('step=results&run=r1');
    expect(put).not.toHaveBeenCalled();
  });

  it('writes once, a moment after the last change', async () => {
    mount();
    await wait(10);
    leave('fam', 'step=models');
    leave('fam', 'step=train');
    await wait(PLACES_SAVE_DELAY_MS + 10);
    expect(put).toHaveBeenCalledTimes(1);
    expect(put.mock.calls[0]![2]).toMatchObject({ places: { fam: { search: 'step=train' } } });
  });

  it('never writes before the first read, then sends what was pending', async () => {
    let answer: (v: ReturnType<typeof stored>) => void = () => undefined;
    get.mockReturnValue(new Promise((r) => (answer = r)) as never);
    mount();
    leave('fam', 'step=train');
    await wait(PLACES_SAVE_DELAY_MS * 2);
    expect(put).not.toHaveBeenCalled();
    answer(stored1('other', 'step=data', 1));
    await wait(10);
    await wait(PLACES_SAVE_DELAY_MS + 10);
    expect(put).toHaveBeenCalledTimes(1);
    expect(put.mock.calls[0]![2]).toMatchObject({
      places: { other: { search: 'step=data' }, fam: { search: 'step=train' } },
    });
  });

  it('keeps working without the server', async () => {
    put.mockRejectedValue(new Error('offline'));
    mount();
    await wait(10);
    leave('fam', 'step=train');
    await wait(PLACES_SAVE_DELAY_MS + 10);
    put.mockResolvedValue(stored({}));
    leave('fam', 'step=results');
    await wait(PLACES_SAVE_DELAY_MS + 10);
    expect(put).toHaveBeenLastCalledWith(
      'p1',
      'pipelines',
      expect.objectContaining({ places: { fam: expect.objectContaining({ search: 'step=results' }) } }),
    );
  });
});
