/**
 * Moving around inside a pipeline: Columns, Models, Review & run. A vertical
 * list beside the page on wide screens and compact tabs under the project flow
 * bar below `xl`; both always visible, every part clickable at any time.
 * `StageNav` closes each part with the previous / next one by name.
 */

import { useEffect, useState, type RefObject } from 'react';
import {
  ArrowLeft,
  ArrowRight,
  Boxes,
  CircleAlert,
  CircleCheck,
  ClipboardCheck,
  Table2,
  type LucideIcon,
} from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { Button } from '@/components/ui/Button';
import { STAGES, type StageInfo, type StageKey, type StageState } from './stageBar.helpers';

const ICONS: Record<StageKey, LucideIcon> = {
  columns: Table2,
  models: Boxes,
  review: ClipboardCheck,
};

export interface StageBarProps {
  current: StageKey;
  stages: Record<StageKey, StageInfo>;
  onGo: (stage: StageKey) => void;
}

function StateIcon({ state }: { state: StageState }) {
  if (state === 'problem') {
    return (
      <CircleAlert size={15} aria-hidden className="shrink-0 text-danger-600 dark:text-danger-400" />
    );
  }
  if (state === 'done') {
    return (
      <CircleCheck
        size={15}
        aria-hidden
        className="shrink-0 text-success-600 dark:text-success-400"
      />
    );
  }
  return null;
}

/** Wide screens: a short vertical list. */
export function StageList({ current, stages, onGo }: StageBarProps) {
  const { t } = useTranslation('studio');
  return (
    <nav
      aria-label={t('stages.aria')}
      data-testid="stage-list"
      className="rounded-[12px] border border-[#ececef] bg-white p-1.5 dark:border-ink-800 dark:bg-ink-900"
    >
      <ul className="space-y-0.5">
        {STAGES.map((key) => {
          const { state, summary } = stages[key];
          const here = key === current;
          const Icon = ICONS[key];
          return (
            <li key={key}>
              <button
                type="button"
                data-testid={`stage-${key}`}
                data-state={state}
                aria-current={here ? 'page' : undefined}
                onClick={() => onGo(key)}
                className={`relative flex w-full items-center gap-2.5 rounded-[9px] py-2 pl-3 pr-2.5 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 ${
                  here
                    ? 'bg-ink-100 dark:bg-ink-800'
                    : 'hover:bg-ink-50 dark:hover:bg-ink-800/60'
                }`}
              >
                {here && (
                  <span
                    aria-hidden
                    className="absolute inset-y-1.5 left-0 w-[3px] rounded-full bg-accent-600 dark:bg-accent-400"
                  />
                )}
                <Icon
                  size={16}
                  className={`shrink-0 ${
                    here ? 'text-accent-700 dark:text-accent-300' : 'text-ink-500 dark:text-ink-400'
                  }`}
                />
                <span className="min-w-0 flex-1">
                  <span
                    className={`block text-[13.5px] leading-tight text-ink-900 dark:text-ink-50 ${
                      here ? 'font-semibold' : 'font-medium'
                    }`}
                  >
                    {t(`stages.names.${key}`)}
                  </span>
                  <span className="mt-0.5 block truncate text-[12px] leading-tight text-ink-500 dark:text-ink-400">
                    {summary}
                  </span>
                </span>
                <StateIcon state={state} />
                <span className="sr-only">
                  {here ? t('stages.here') : t(`stages.state.${state}`)}
                </span>
              </button>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}

/** Below `xl`: compact tabs that stay under the shell's bars. */
export function StageTabs({ current, stages, onGo }: StageBarProps) {
  const { t } = useTranslation('studio');
  return (
    <nav
      aria-label={t('stages.aria')}
      data-testid="stage-tabs"
      className="sticky top-[var(--shell-top,0px)] z-[8] -mx-4 border-b border-[#ececef] bg-canvas px-4 dark:border-ink-800 dark:bg-ink-950 sm:-mx-6 sm:px-6"
    >
      <ul className="flex h-11 items-stretch gap-1 sm:gap-4">
        {STAGES.map((key) => {
          const here = key === current;
          return (
            <li key={key} className="min-w-0 flex-1 sm:flex-none">
              <button
                type="button"
                data-testid={`stage-${key}`}
                data-state={stages[key].state}
                aria-current={here ? 'page' : undefined}
                onClick={() => onGo(key)}
                className={`flex h-full w-full items-center justify-center gap-1.5 border-b-2 px-1 text-[13px] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent-500 ${
                  here
                    ? 'border-accent-600 font-semibold text-ink-900 dark:border-accent-400 dark:text-ink-50'
                    : 'border-transparent font-medium text-ink-600 hover:text-ink-900 dark:text-ink-300 dark:hover:text-ink-50'
                }`}
              >
                <span className="truncate">{t(`stages.names.${key}`)}</span>
                <StateIcon state={stages[key].state} />
                <span className="sr-only">
                  {here ? t('stages.here') : t(`stages.state.${stages[key].state}`)}
                </span>
              </button>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}

/**
 * The shell's `<main>` is an (unused) scroll box, which would trap anything
 * sticky inside the editor. While mounted it clips sideways only, and the bars
 * stuck above it (top bar, project flow bar) are measured so the editor's own
 * sticky parts rest right under them (`--shell-top`).
 */
export function useShellTop(ref: RefObject<HTMLElement>, ready: boolean): number {
  const [top, setTop] = useState(0);
  useEffect(() => {
    const main = ready ? ref.current?.closest('main') : null;
    const parent = main?.parentElement;
    if (!main || !parent) return;
    const previous = main.style.overflow;
    main.style.overflow = 'clip visible';
    const measure = () => {
      let sum = 0;
      for (const el of [...parent.children]) {
        if (el === main) break;
        if (getComputedStyle(el).position === 'sticky') sum += (el as HTMLElement).offsetHeight;
      }
      setTop(sum);
    };
    measure();
    const observer = new MutationObserver(measure);
    observer.observe(parent, { childList: true });
    window.addEventListener('resize', measure);
    return () => {
      main.style.overflow = previous;
      observer.disconnect();
      window.removeEventListener('resize', measure);
    };
  }, [ref, ready]);
  return top;
}

export function StageNav({
  current,
  onGo,
}: {
  current: StageKey;
  onGo: (stage: StageKey) => void;
}) {
  const { t } = useTranslation('studio');
  const i = STAGES.indexOf(current);
  const back = STAGES[i - 1];
  const next = STAGES[i + 1];
  return (
    <nav
      aria-label={t('stages.navAria')}
      className="mt-6 flex flex-wrap items-center justify-between gap-2 border-t border-[#ececef] pt-4 dark:border-ink-800"
    >
      {back ? (
        <Button icon={ArrowLeft} onClick={() => onGo(back)}>
          {t('stages.back', { stage: t(`stages.names.${back}`) })}
        </Button>
      ) : (
        <span />
      )}
      {next && (
        <Button variant="primary" onClick={() => onGo(next)}>
          {t('stages.next', { stage: t(`stages.names.${next}`) })}
          <ArrowRight className="h-4 w-4 shrink-0" aria-hidden />
        </Button>
      )}
    </nav>
  );
}
