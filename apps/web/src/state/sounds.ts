/**
 * The person's sound settings: stored in `ui.sounds` (follows them across
 * devices) with a per-user localStorage copy so the first cue after a reload
 * does not wait for the network.
 */
import { useCallback, useEffect, useMemo } from 'react';
import { useAuthStore } from '@/state/auth';
import { useSaveUiState, useUiStateMap } from '@/state/uiState';
import { normalizeSoundSettings, setSoundSettings, soundEngine, type SoundSettings } from '@/lib/sounds';

const LOCAL_PREFIX = 'pycaret-sounds:';

function readLocal(userId: string | null): unknown {
  if (!userId || typeof localStorage === 'undefined') return undefined;
  try {
    const raw = localStorage.getItem(LOCAL_PREFIX + userId);
    return raw ? JSON.parse(raw) : undefined;
  } catch {
    return undefined;
  }
}

function writeLocal(userId: string | null, value: SoundSettings): void {
  if (!userId || typeof localStorage === 'undefined') return;
  try {
    localStorage.setItem(LOCAL_PREFIX + userId, JSON.stringify(value));
  } catch {
    /* blocked: the server copy is enough */
  }
}

/** Settings + saver. Also keeps the sound engine in step (mount once in the shell, and in the panel). */
export function useSoundSettings(): { settings: SoundSettings; save: (next: SoundSettings) => void } {
  const userId = useAuthStore((s) => s.user?.id ?? null);
  const { map } = useUiStateMap();
  const saveKey = useSaveUiState();
  const server = map['ui.sounds'];
  const serverKey = JSON.stringify(server ?? null);
  const settings = useMemo(
    () => normalizeSoundSettings(server ?? readLocal(userId)),
    // eslint-disable-next-line react-hooks/exhaustive-deps -- keyed by content
    [serverKey, userId],
  );
  useEffect(() => {
    setSoundSettings(settings);
    soundEngine.installUnlock();
  }, [settings]);
  useEffect(() => {
    if (server) writeLocal(userId, settings);
  }, [server, settings, userId]);
  const save = useCallback(
    (next: SoundSettings) => {
      writeLocal(userId, next);
      setSoundSettings(next);
      void saveKey('ui.sounds', next);
    },
    [saveKey, userId],
  );
  return { settings, save };
}
