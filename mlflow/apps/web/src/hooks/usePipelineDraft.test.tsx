import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';
import { act, renderHook, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { DRAFT_SAVE_DELAY_MS, usePipelineDraft, type PipelineDraft } from './usePipelineDraft';

const put = vi.fn();
vi.mock('@/api/projectState', () => ({
  projectStateApi: {
    list: vi.fn().mockResolvedValue([]),
    put: (...a: unknown[]) => put(...a),
    remove: vi.fn().mockResolvedValue(undefined),
  },
}));

function wrapper({ children }: { children: ReactNode }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
}

const draft = (at: number): PipelineDraft => ({
  v: 1,
  specId: 's1',
  version: 1,
  steps: [],
  modelSelection: { mode: 'single' },
  open: {},
  at,
});

function mount() {
  return renderHook(
    () => usePipelineDraft({ userId: 'u1', projectId: 'p1', family: 'f1', specId: 's1', enabled: true }),
    { wrapper },
  );
}

describe('usePipelineDraft save state', () => {
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    localStorage.clear();
    put.mockReset();
    put.mockResolvedValue({});
  });
  afterEach(() => vi.useRealTimers());

  it('says saving, then saved once the server has the draft', async () => {
    put.mockResolvedValue({});
    const { result } = mount();
    expect(result.current.state.phase).toBe('idle');
    act(() => {
      result.current.save(draft(1000));
    });
    expect(result.current.state).toEqual({ phase: 'saving', at: 1000 });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(DRAFT_SAVE_DELAY_MS + 10);
    });
    await waitFor(() => expect(result.current.state).toEqual({ phase: 'saved', at: 1000 }));
    expect(put).toHaveBeenCalledTimes(1);
  });

  it('says offline when only this browser has it', async () => {
    put.mockRejectedValue(new Error('network'));
    const { result } = mount();
    act(() => {
      result.current.save(draft(2000));
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(DRAFT_SAVE_DELAY_MS + 10);
    });
    await waitFor(() => expect(result.current.state).toEqual({ phase: 'offline', at: 2000 }));
  });

  it('says failed when the browser cannot store it', () => {
    const spy = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('quota');
    });
    const { result } = mount();
    let kept = true;
    act(() => {
      kept = result.current.save(draft(3000));
    });
    expect(kept).toBe(false);
    expect(result.current.state.phase).toBe('failed');
    spy.mockRestore();
  });

  it('does not send a draft per keystroke: only the last one, after the delay', async () => {
    put.mockResolvedValue({});
    const { result } = mount();
    act(() => {
      result.current.save(draft(1));
      result.current.save(draft(2));
      result.current.save(draft(3));
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(DRAFT_SAVE_DELAY_MS + 10);
    });
    expect(put).toHaveBeenCalledTimes(1);
    expect(put.mock.calls[0]![2]).toMatchObject({ at: 3 });
  });
});
