/**
 * Downloads in progress, kept apart from the page that started them: the
 * person can keep working and change page while a model or a zip arrives.
 * `DownloadTray` (in the shell) shows progress, errors, Retry and Cancel.
 */
import { create } from 'zustand';
import { fetchFile, saveBlob, type FetchedFile } from '@/api/downloads';

export interface DownloadSpec {
  /** Same key = same download: asking again while it runs does nothing. */
  key: string;
  /** What the tray calls it (model name, "All models"...). */
  label: string;
  /** API path with query. */
  path: string;
  filename: string;
  /** Size if known, for the progress bar. */
  expectedBytes?: number | null;
}

export type DownloadStatus = 'running' | 'done' | 'error';

export interface DownloadItem extends DownloadSpec {
  status: DownloadStatus;
  loaded: number;
  total: number | null;
  error: unknown;
  /** HTTP status of the failure (422: the server cannot make this format). */
  errorStatus: number | null;
}

interface DownloadsState {
  items: DownloadItem[];
  start: (spec: DownloadSpec) => Promise<boolean>;
  cancel: (key: string) => void;
  dismiss: (key: string) => void;
  /** Sign-out: stops everything and empties the tray. */
  reset: () => void;
}

const controllers = new Map<string, AbortController>();
/** Finished ones leave the tray on their own. */
export const DONE_VISIBLE_MS = 4000;

export const useDownloads = create<DownloadsState>((set, get) => {
  const update = (key: string, patch: Partial<DownloadItem>) =>
    set((s) => ({ items: s.items.map((i) => (i.key === key ? { ...i, ...patch } : i)) }));
  const drop = (key: string) => set((s) => ({ items: s.items.filter((i) => i.key !== key) }));
  return {
    items: [],
    start: async (spec) => {
      if (controllers.has(spec.key)) return false;
      const controller = new AbortController();
      controllers.set(spec.key, controller);
      const item: DownloadItem = {
        ...spec,
        status: 'running',
        loaded: 0,
        total: spec.expectedBytes ?? null,
        error: null,
        errorStatus: null,
      };
      set((s) => ({ items: [...s.items.filter((i) => i.key !== spec.key), item] }));
      let last = 0;
      try {
        const file: FetchedFile = await fetchFile(spec.path, {
          signal: controller.signal,
          onProgress: (loaded, total) => {
            // A few updates per second are enough; each one re-renders the tray.
            const now = Date.now();
            if (now - last < 200) return;
            last = now;
            update(spec.key, { loaded, ...(total ? { total } : {}) });
          },
        });
        saveBlob(file.blob, spec.filename);
        update(spec.key, { status: 'done', loaded: file.blob.size, total: file.blob.size });
        setTimeout(() => {
          if (get().items.find((i) => i.key === spec.key)?.status === 'done') drop(spec.key);
        }, DONE_VISIBLE_MS);
        return true;
      } catch (error) {
        if (controller.signal.aborted) drop(spec.key);
        else {
          const errorStatus =
            (error as { response?: { status?: number } } | null)?.response?.status ?? null;
          update(spec.key, { status: 'error', error, errorStatus });
        }
        return false;
      } finally {
        controllers.delete(spec.key);
      }
    },
    cancel: (key) => controllers.get(key)?.abort(),
    dismiss: drop,
    reset: () => {
      for (const c of controllers.values()) c.abort();
      if (get().items.length > 0) set({ items: [] });
    },
  };
});

/** Whether this download is running (its button shows so). */
export function useDownloadRunning(key: string): boolean {
  return useDownloads((s) => s.items.some((i) => i.key === key && i.status === 'running'));
}
