import { beforeEach, describe, expect, it, vi } from 'vitest';
import { renderHook, waitFor } from '@testing-library/react';
import { useAuthStore } from '@/state/auth';
import { loadImageBlob, resetImageCache, useAuthImage } from './authImage';

const m = vi.hoisted(() => ({ blob: vi.fn() }));
vi.mock('@/api/imageEndpoints', async (orig) => ({
  ...(await orig<typeof import('@/api/imageEndpoints')>()),
  imageSourcesApi: { blob: m.blob },
}));

beforeEach(() => {
  vi.clearAllMocks();
  resetImageCache();
  m.blob.mockResolvedValue(new Blob(['x']));
  URL.createObjectURL = vi.fn(() => 'blob:one');
  URL.revokeObjectURL = vi.fn();
});

describe('authenticated images', () => {
  it('fetches once for the same path (cache and in-flight sharing)', async () => {
    await Promise.all([loadImageBlob('/a'), loadImageBlob('/a')]);
    await loadImageBlob('/a');
    expect(m.blob).toHaveBeenCalledTimes(1);
  });

  it('gives an object URL and revokes it on unmount', async () => {
    const { result, unmount } = renderHook(() => useAuthImage('/a'));
    expect(result.current.status).toBe('loading');
    await waitFor(() => expect(result.current).toEqual({ status: 'ready', url: 'blob:one' }));
    unmount();
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:one');
  });

  it('waits while there is no path and reports failures', async () => {
    const idle = renderHook(() => useAuthImage(null));
    expect(idle.result.current.status).toBe('loading');
    expect(m.blob).not.toHaveBeenCalled();
    m.blob.mockRejectedValueOnce(new Error('nope'));
    const bad = renderHook(() => useAuthImage('/bad'));
    await waitFor(() => expect(bad.result.current.status).toBe('error'));
  });

  it('forgets every photo when the session ends', async () => {
    useAuthStore.setState({ refreshToken: 'r1' });
    await loadImageBlob('/a');
    expect(m.blob).toHaveBeenCalledTimes(1);
    useAuthStore.setState({ refreshToken: null });
    await loadImageBlob('/a');
    expect(m.blob).toHaveBeenCalledTimes(2);
  });
});
