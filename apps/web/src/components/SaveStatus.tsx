/**
 * The pipeline editor keeps what you type by itself. This says so, and when:
 * "Saved · 3 seconds ago", or that it only reached this browser. A version is
 * a separate, deliberate thing (Versions menu, or the moment you train).
 */
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { DraftSaveState } from '@/hooks/usePipelineDraft';
import { formatRelativeTime } from '@/i18n/format';

/** Re-renders every `ms` so "3 seconds ago" keeps moving. */
function useNow(ms: number, on: boolean): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!on) return;
    setNow(Date.now());
    const id = setInterval(() => setNow(Date.now()), ms);
    return () => clearInterval(id);
  }, [ms, on]);
  return now;
}

export function SaveStatus({
  dirty,
  kept,
  state,
}: {
  /** There are edits that are not in a saved version. */
  dirty: boolean;
  /** This browser holds them (leaving loses nothing). */
  kept: boolean;
  state: DraftSaveState;
}) {
  const { t } = useTranslation('studio');
  const now = useNow(5000, dirty && state.at !== null);
  if (!dirty) {
    return (
      <span data-testid="save-status" data-phase="version" className="text-[12.5px]">
        {t('editor.allSaved')}
      </span>
    );
  }
  if (!kept || state.phase === 'failed') {
    return (
      <span
        data-testid="save-status"
        data-phase="failed"
        role="status"
        title={t('editor.notKeptHelp')}
        className="pill-warn"
      >
        {t('editor.notKept')}
      </span>
    );
  }
  const ago = state.at ? formatRelativeTime(state.at, now) : '';
  const text =
    state.phase === 'saving'
      ? t('editor.savingDraft')
      : state.phase === 'offline'
        ? t('editor.offlineDraft', { ago })
        : state.at
          ? t('editor.savedAgo', { ago })
          : t('editor.savedDraft');
  return (
    <span
      data-testid="save-status"
      data-phase={state.phase}
      role="status"
      title={t('editor.draftHelp')}
      className={state.phase === 'offline' ? 'pill-warn' : 'pill-neutral'}
    >
      {text}
    </span>
  );
}
