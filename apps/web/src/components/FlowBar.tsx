/**
 * Project flow bar: Data > Pipeline > Train > Results > Deploy > Monitor.
 *
 * One slim row under the top bar on every project page (mounted by Layout, so
 * it also sits above the pipeline editor). The step the route belongs to is
 * "you are here" (`aria-current="step"`), finished steps carry a check, and
 * every step is a link. The row scrolls sideways on phones; its height is
 * fixed, so nothing moves while counts load.
 */
import { useEffect, useRef } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { Check, ChevronRight } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useFlowBar } from '@/hooks/useFlowBar';
import { currentFlowStep, FLOW_STEPS } from '@/components/flowSteps';
import { HelpTip } from '@/components/ui/HelpTip';

const BAR = 'h-10 shrink-0 border-b border-[#ececef] bg-white dark:border-ink-800 dark:bg-ink-900';

export interface FlowBarProps {
  wsId: string;
  projectId: string;
  routeId: string;
  /** Pipeline on screen, from the URL or the run being shown. */
  pipelineId?: string | null;
  runStatus?: string | null;
  /** Run whose page (or one of its models' pages) is on screen. */
  runId?: string | null;
  runExperimentId?: string | null;
  runSpecId?: string | null;
}

/** Same footprint as the bar: shown while the project of a flat URL (run, deployment, model) is unknown. */
export function FlowBarPlaceholder() {
  return <div aria-hidden data-testid="flow-bar-placeholder" className={BAR} />;
}

export function FlowBar({
  wsId,
  projectId,
  routeId,
  pipelineId,
  runStatus,
  runId,
  runExperimentId,
  runSpecId,
}: FlowBarProps) {
  const { t } = useTranslation('workspaces');
  const { search } = useLocation();
  const tab = new URLSearchParams(search).get('tab');
  const current = currentFlowStep({ routeId, tab, runStatus });
  const { steps, hrefs } = useFlowBar(wsId, projectId, pipelineId, {
    step: current,
    runId,
    runExperimentId,
    runSpecId,
  });
  const currentRef = useRef<HTMLAnchorElement | null>(null);
  const rowRef = useRef<HTMLElement | null>(null);

  // Keep "you are here" in view on narrow screens (scrolls the row only).
  useEffect(() => {
    const el = currentRef.current;
    const row = rowRef.current;
    if (!el || !row || row.scrollWidth <= row.clientWidth) return;
    row.scrollLeft = el.offsetLeft - (row.clientWidth - el.offsetWidth) / 2;
  }, [current]);

  return (
    <nav
      ref={rowRef}
      aria-label={t('flow.bar.aria')}
      data-testid="flow-bar"
      className={`sticky top-[52px] z-10 overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden ${BAR}`}
    >
      <ol className="relative flex h-full w-max min-w-full items-center gap-0.5 px-4 text-[13px] sm:px-6">
        {steps.map((s, i) => {
          const isCurrent = s.key === current;
          const index = FLOW_STEPS.indexOf(s.key) + 1;
          const stateClass = isCurrent
            ? 'bg-accent-50 font-semibold text-accent-700 ring-1 ring-inset ring-accent-200 dark:bg-accent-950 dark:text-accent-300 dark:ring-accent-800'
            : s.state === 'done'
              ? 'text-ink-700 hover:bg-ink-100 dark:text-ink-300 dark:hover:bg-ink-800'
              : 'text-ink-500 hover:bg-ink-100 dark:text-ink-400 dark:hover:bg-ink-800';
          const dot = isCurrent
            ? 'border-accent-600 bg-accent-600 text-white dark:border-accent-400 dark:bg-accent-400 dark:text-ink-900'
            : s.state === 'done'
              ? 'border-ink-800 bg-ink-800 text-white dark:border-ink-200 dark:bg-ink-200 dark:text-ink-900'
              : 'border-ink-300 text-ink-500 dark:border-ink-600 dark:text-ink-400';
          return (
            <li key={s.key} className="flex shrink-0 items-center gap-0.5">
              {i > 0 ? <ChevronRight aria-hidden className="h-3.5 w-3.5 text-ink-300 dark:text-ink-600" /> : null}
              <Link
                to={hrefs[s.key]}
                ref={isCurrent ? currentRef : undefined}
                aria-current={isCurrent ? 'step' : undefined}
                data-testid={`flowbar-${s.key}`}
                data-state={s.state}
                data-current={isCurrent ? 'true' : 'false'}
                className={`flex h-8 items-center gap-1.5 whitespace-nowrap rounded-lg px-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 ${stateClass}`}
              >
                <span className={`flex h-[18px] w-[18px] shrink-0 items-center justify-center rounded-full border text-[10.5px] ${dot}`}>
                  {s.state === 'done' ? <Check className="h-3 w-3" strokeWidth={3} aria-hidden /> : index}
                </span>
                <span>{t(`flow.steps.${s.key}`)}</span>
                <span className="sr-only">{isCurrent ? t('flow.bar.current') : t(`flow.state.${s.state}`)}</span>
              </Link>
            </li>
          );
        })}
        <li className="flex shrink-0 items-center pl-1">
          <HelpTip id="workspace.flowSteps" />
        </li>
      </ol>
    </nav>
  );
}
