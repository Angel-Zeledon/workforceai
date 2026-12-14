/**
 * Authenticated image bytes. `<img src>` cannot send the bearer token, so the
 * bytes are fetched through the API client and shown from an object URL.
 * A small LRU of blobs (not URLs) avoids refetching while scrolling; every
 * component makes and revokes its own object URL.
 */
import { useEffect, useState } from 'react';
import { imageSourcesApi } from '@/api/imageEndpoints';
import { useAuthStore } from '@/state/auth';

const MAX_CACHED = 300;
const cache = new Map<string, Blob>();
const inflight = new Map<string, Promise<Blob>>();

/** Test helper. */
export function resetImageCache(): void {
  cache.clear();
  inflight.clear();
}

// Photos of one account must not outlive its session in this tab.
useAuthStore.subscribe((state, prev) => {
  if (prev.refreshToken && !state.refreshToken) resetImageCache();
});

export function loadImageBlob(path: string): Promise<Blob> {
  const hit = cache.get(path);
  if (hit) {
    cache.delete(path);
    cache.set(path, hit); // most recent last
    return Promise.resolve(hit);
  }
  const pending = inflight.get(path);
  if (pending) return pending;
  const p = imageSourcesApi
    .blob(path)
    .then((blob) => {
      cache.set(path, blob);
      if (cache.size > MAX_CACHED) cache.delete(cache.keys().next().value as string);
      return blob;
    })
    .finally(() => inflight.delete(path));
  inflight.set(path, p);
  return p;
}

export type AuthImageState =
  | { status: 'loading'; url: null }
  | { status: 'ready'; url: string }
  | { status: 'error'; url: null };

/** Object URL of an authenticated image; `path` null waits (e.g. not in view yet). */
export function useAuthImage(path: string | null): AuthImageState {
  const [state, setState] = useState<AuthImageState>({ status: 'loading', url: null });
  useEffect(() => {
    if (!path) {
      setState({ status: 'loading', url: null });
      return;
    }
    let alive = true;
    let objectUrl: string | null = null;
    setState({ status: 'loading', url: null });
    loadImageBlob(path)
      .then((blob) => {
        if (!alive) return;
        objectUrl = URL.createObjectURL(blob);
        setState({ status: 'ready', url: objectUrl });
      })
      .catch(() => {
        if (alive) setState({ status: 'error', url: null });
      });
    return () => {
      alive = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [path]);
  return state;
}
