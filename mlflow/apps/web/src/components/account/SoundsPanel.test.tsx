import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { SoundsPanel } from './SoundsPanel';
import { useAuthStore } from '@/state/auth';
import { soundEngine } from '@/lib/sounds';

const putMock = vi.fn();
const playMock = vi.fn();

vi.mock('@/api/uiState', () => ({
  uiStateApi: {
    list: () => Promise.resolve([]),
    put: (k: string, v: unknown) => {
      putMock(k, v);
      return Promise.resolve({ key: k, value: v, updated_at: null });
    },
  },
}));
vi.mock('@/lib/sounds', async (orig) => {
  const real = await orig<typeof import('@/lib/sounds')>();
  return { ...real, playCue: (...a: unknown[]) => playMock(...a) };
});

function renderPanel() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <SoundsPanel />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  putMock.mockClear();
  playMock.mockClear();
  const store = new Map<string, string>();
  vi.stubGlobal('localStorage', {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => void store.set(k, v),
    removeItem: (k: string) => void store.delete(k),
    clear: () => store.clear(),
  });
  soundEngine.reset();
  useAuthStore.setState({ user: { id: 'u1', email: 'a@b.c' } as never });
});

describe('SoundsPanel', () => {
  it('shows the defaults: master on, click off', () => {
    renderPanel();
    expect(screen.getByRole('switch', { name: 'Play sounds' })).toBeChecked();
    expect(screen.getByRole('switch', { name: 'Sound: Finished' })).toBeChecked();
    expect(screen.getByRole('switch', { name: 'Sound: Click confirmation' })).not.toBeChecked();
  });

  it('toggling a cue saves ui.sounds and a localStorage copy', async () => {
    renderPanel();
    await userEvent.click(screen.getByRole('switch', { name: 'Sound: Failed' }));
    await waitFor(() => expect(putMock).toHaveBeenCalled());
    const [key, value] = putMock.mock.calls[0] as [string, { cues: Record<string, boolean> }];
    expect(key).toBe('ui.sounds');
    expect(value.cues.failure).toBe(false);
    expect(JSON.parse(localStorage.getItem('pycaret-sounds:u1') ?? '{}').cues.failure).toBe(false);
  });

  it('the volume slider saves the new level', async () => {
    renderPanel();
    const slider = screen.getByLabelText('Volume');
    fireEvent.change(slider, { target: { value: '65' } });
    await waitFor(() => expect(putMock).toHaveBeenCalled());
    expect((putMock.mock.calls[0][1] as { volume: number }).volume).toBeCloseTo(0.65);
  });

  it('a sample plays as a preview, even for a cue that is off', async () => {
    renderPanel();
    await userEvent.click(screen.getByRole('button', { name: 'Play sample: Click confirmation' }));
    expect(playMock).toHaveBeenCalledWith('click', { preview: true });
  });

  it('every setting has a help tip', () => {
    renderPanel();
    expect(screen.getAllByRole('button', { name: /^About / }).length).toBeGreaterThanOrEqual(10);
  });

  it('turning the master off disables the per-cue switches', async () => {
    renderPanel();
    await userEvent.click(screen.getByRole('switch', { name: 'Play sounds' }));
    expect(screen.getByRole('switch', { name: 'Sound: Alert' })).toBeDisabled();
  });
});
