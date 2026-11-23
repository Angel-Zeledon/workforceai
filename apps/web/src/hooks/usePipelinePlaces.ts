/**
 * Keeps where each pipeline was left on the server (per user and project), so it follows
 * the person to another browser or device. Mounted once, in the shell.
 *
 * Reads on entering a project and when the window gets focus, and merges (the
 * newest of each thing wins). Writes a moment after the last change, and at
 * once when the tab is hidden; never before the first read, so an old tab
 * cannot wipe what another device stored. All best effort: without the server
 * the browser's own copy still works.
 */
import { useEffect, useRef } from 'react';
import { useQuery } from '@tanstack/react-query';
import { projectStateApi } from '@/api/projectState';
import { mergeIntoPlaces, parsePlaces, readPlaces, setPlacesChangeHandler } from '@/nav/pipelinePlaces';
import { useAuthStore } from '@/state/auth';
import { beforeSignOut } from '@/state/beforeSignOut';

const KEY = 'pipelines';
export const PLACES_SAVE_DELAY_MS = 1200;

export function usePipelinePlacesSync(projectId: string | undefined): void {
  const userId = useAuthStore((s) => s.user?.id ?? null);
  const remote = useQuery({
    queryKey: ['my-state', userId, projectId, KEY],
    queryFn: () => projectStateApi.get(projectId!, KEY),
    enabled: !!userId && !!projectId,
    staleTime: 15_000,
    refetchOnWindowFocus: true,
    retry: 1,
  });

  /** Projects whose stored memory has been read (and merged) at least once. */
  const readOnce = useRef(new Set<string>());
  /** Projects changed since the last write. */
  const dirty = useRef(new Set<string>());
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const user = useRef(userId);
  user.current = userId;

  useEffect(() => {
    const flush = () => {
      if (timer.current) clearTimeout(timer.current);
      timer.current = null;
      const uid = user.current;
      const sent: Promise<unknown>[] = [];
      for (const id of [...dirty.current]) {
        if (!uid || !readOnce.current.has(`${uid}:${id}`)) continue;
        dirty.current.delete(id);
        sent.push(
          projectStateApi.put(id, KEY, readPlaces(uid, id)).catch(() => {
            // Offline or refused: the next change tries again.
            dirty.current.add(id);
          }),
        );
      }
      return Promise.all(sent);
    };
    const off = beforeSignOut(flush);
    const schedule = () => {
      if (timer.current) clearTimeout(timer.current);
      timer.current = setTimeout(() => void flush(), PLACES_SAVE_DELAY_MS);
    };
    setPlacesChangeHandler((uid, id) => {
      if (uid !== user.current) return;
      dirty.current.add(id);
      schedule();
    });
    const onHide = () => {
      if (document.visibilityState === 'hidden') void flush();
    };
    document.addEventListener('visibilitychange', onHide);
    return () => {
      document.removeEventListener('visibilitychange', onHide);
      off();
      setPlacesChangeHandler(null);
      if (timer.current) clearTimeout(timer.current);
    };
  }, []);

  const { data } = remote;
  useEffect(() => {
    if (!userId || !projectId || !data) return;
    if (data.value) mergeIntoPlaces(userId, projectId, parsePlaces(data.value));
    readOnce.current.add(`${userId}:${projectId}`);
    // Changes made while it was loading go out now.
    if (dirty.current.has(projectId) && !timer.current) {
      timer.current = setTimeout(() => {
        timer.current = null;
        dirty.current.delete(projectId);
        projectStateApi.put(projectId, KEY, readPlaces(userId, projectId)).catch(() => {
          dirty.current.add(projectId);
        });
      }, PLACES_SAVE_DELAY_MS);
    }
  }, [data, userId, projectId]);

  // Another person in the same tab: nothing of the previous one is sent.
  useEffect(() => {
    const pending = dirty.current;
    return () => pending.clear();
  }, [userId]);
}
