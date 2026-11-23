import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

vi.mock('@/api/projectState', () => ({ projectStateApi: { get: vi.fn(), put: vi.fn() } }));

import { projectStateApi } from '@/api/projectState';
import { FLOW_SAVE_DELAY_MS, useFlowSync } from '@/hooks/useFlowSync';
import { readFlowMemory, recordRunStarted, resetFlowMemory, updateFlowMemory } from '@/nav/flowMemory';
import { useAuthStore } from '@/state/auth';

const get = vi.mocked(projectStateApi.get);
const put = vi.mocked(projectStateApi.put);
const stored = (value: unknown) => ({ key: 'flow', value, updated_at: null });

function Probe() {
  useFlowSync('p1');
  return null;
}
const mount = () =>
  render(
    <QueryClientProvider client={new QueryClient()}>
      <Probe />
    </QueryClientProvider>,
  );
const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));
const start = (id: string, at: number) => act(() => updateFlowMemory('u1', 'p1', (m) => recordRunStarted(m, id, at)));

beforeEach(() => {
  vi.useFakeTimers();
  sessionStorage.clear();
  localStorage.clear();
  resetFlowMemory();
  useAuthStore.setState({ user: { id: 'u1' } as never });
  get.mockReset().mockResolvedValue(stored(null));
  put.mockReset().mockResolvedValue(stored({}));
});
afterEach(() => vi.useRealTimers());

describe('useFlowSync', () => {
  it('brings what another device stored, the newest of each thing', async () => {
    updateFlowMemory('u1', 'p1', (m) => recordRunStarted(m, 'mine', 10));
    get.mockResolvedValue(
      stored({ v: 1, steps: { data: { url: '/d', at: 5 } }, runs: {}, run: { id: 'theirs', at: 20 } }),
    );
    mount();
    await wait(10);
    const mem = readFlowMemory('u1', 'p1');
    expect(mem.run?.id).toBe('theirs');
    expect(mem.steps.data?.url).toBe('/d');
    expect(mem.runs.mine).toBeDefined();
    expect(put).not.toHaveBeenCalled();
  });

  it('writes once, a moment after the last change', async () => {
    mount();
    await wait(10);
    start('a', 1);
    start('b', 2);
    await wait(FLOW_SAVE_DELAY_MS + 10);
    expect(put).toHaveBeenCalledTimes(1);
    expect(put.mock.calls[0]![2]).toMatchObject({ run: { id: 'b' } });
  });

  it('never writes before the first read, then sends what was pending', async () => {
    let answer: (v: ReturnType<typeof stored>) => void = () => undefined;
    get.mockReturnValue(new Promise((r) => (answer = r)) as never);
    mount();
    start('a', 1);
    await wait(FLOW_SAVE_DELAY_MS * 2);
    expect(put).not.toHaveBeenCalled();
    answer(stored({ v: 1, steps: {}, runs: { old: { at: 0 } } }));
    await wait(FLOW_SAVE_DELAY_MS + 10);
    expect(put).toHaveBeenCalledTimes(1);
    expect(put.mock.calls[0]![2]).toMatchObject({ runs: { old: { at: 0 } }, run: { id: 'a' } });
  });

  it('keeps working without the server', async () => {
    put.mockRejectedValue(new Error('offline'));
    mount();
    await wait(10);
    start('a', 1);
    await wait(FLOW_SAVE_DELAY_MS + 10);
    expect(readFlowMemory('u1', 'p1').run?.id).toBe('a');
    put.mockResolvedValue(stored({}));
    start('b', 2);
    await wait(FLOW_SAVE_DELAY_MS + 10);
    expect(put).toHaveBeenLastCalledWith('p1', 'flow', expect.objectContaining({ run: { id: 'b', at: 2 } }));
  });
});
