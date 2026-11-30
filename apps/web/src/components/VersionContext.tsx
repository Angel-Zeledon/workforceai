/**
 * Says when what is on screen is not "the newest version, with its newest
 * run": an older version is open, or the run shown was trained with another
 * version than the one open. Each with the way to the other one.
 */
import { Info } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { Button } from '@/components/ui/Button';

const BOX =
  'flex flex-wrap items-center justify-between gap-x-4 gap-y-2 rounded-[12px] border border-amber-200 bg-amber-50 px-3.5 py-2 text-[13px] text-ink-800 dark:border-amber-900 dark:bg-amber-950/40 dark:text-ink-100';

export interface VersionRef {
  id: string;
  version: number;
}

export function VersionContext({
  current,
  versions,
  runVersion,
  showRun,
  onOpen,
}: {
  current: VersionRef;
  versions: readonly VersionRef[];
  /** Version the run on screen was trained with, when known. */
  runVersion: number | null;
  /** Whether a run is on screen (Train / Results / Deploy). */
  showRun: boolean;
  onOpen: (id: string) => void;
}) {
  const { t } = useTranslation('studio');
  const newest = versions.reduce<VersionRef | null>((a, v) => (!a || v.version > a.version ? v : a), null);
  const older = newest && newest.version > current.version ? newest : null;
  const runOn =
    showRun && runVersion != null && runVersion !== current.version
      ? versions.find((v) => v.version === runVersion)
      : undefined;
  if (!older && !runOn) return null;
  return (
    <>
      {older && (
        <div role="status" data-testid="older-version" className={BOX}>
          <span className="flex items-start gap-2">
            <Info aria-hidden className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
            <span>
              {t('context.older', { version: current.version, newest: older.version })}
            </span>
          </span>
          <Button onClick={() => onOpen(older.id)}>{t('context.openVersion', { version: older.version })}</Button>
        </div>
      )}
      {runOn && (
        <div role="status" data-testid="other-version-run" className={BOX}>
          <span className="flex items-start gap-2">
            <Info aria-hidden className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
            <span>{t('context.runOther', { runVersion: runOn.version, version: current.version })}</span>
          </span>
          <Button onClick={() => onOpen(runOn.id)}>{t('context.openVersion', { version: runOn.version })}</Button>
        </div>
      )}
    </>
  );
}
