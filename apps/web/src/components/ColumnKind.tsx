/** Icon and plain label of a column's type ("Number", "Category", ...). */

import { AlignLeft, CalendarDays, CircleDashed, Hash, Tag, ToggleLeft } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { kindKey, type KindKey } from './columnKind.helpers';

const ICONS: Record<KindKey, typeof Hash> = {
  numeric: Hash,
  categorical: Tag,
  datetime: CalendarDays,
  boolean: ToggleLeft,
  text: AlignLeft,
  empty: CircleDashed,
  other: CircleDashed,
};
const TONE: Record<KindKey, string> = {
  numeric: 'bg-sky-100 text-sky-700 dark:bg-sky-500/15 dark:text-sky-300',
  categorical: 'bg-violet-100 text-violet-700 dark:bg-violet-500/15 dark:text-violet-300',
  datetime: 'bg-teal-100 text-teal-700 dark:bg-teal-500/15 dark:text-teal-300',
  boolean: 'bg-amber-100 text-amber-700 dark:bg-amber-500/15 dark:text-amber-300',
  text: 'bg-lime-100 text-lime-700 dark:bg-lime-500/15 dark:text-lime-300',
  empty: 'bg-ink-100 text-ink-600 dark:bg-ink-800 dark:text-ink-300',
  other: 'bg-ink-100 text-ink-600 dark:bg-ink-800 dark:text-ink-300',
};

export function KindIcon({ kind, size = 'md' }: { kind: string; size?: 'sm' | 'md' }) {
  const key = kindKey(kind);
  const Icon = ICONS[key];
  return (
    <span
      aria-hidden
      className={`flex shrink-0 items-center justify-center rounded-[7px] ${TONE[key]} ${
        size === 'sm' ? 'h-5 w-5' : 'h-7 w-7'
      }`}
    >
      <Icon size={size === 'sm' ? 12 : 15} />
    </span>
  );
}

export function KindLabel({ kind }: { kind: string }) {
  const { t } = useTranslation('studio');
  return <>{t(`board.kinds.${kindKey(kind)}`)}</>;
}
