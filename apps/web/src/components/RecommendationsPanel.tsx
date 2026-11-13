/**
 * The deterministic recommendation engine, surfaced in the Pipeline Studio.
 *
 * `GET /data-sources/:id/recommendations` (engine rules in
 * `packages/engine/pycaret/steps/recommender.py`) is rule-based: no model is
 * trained and nothing is sent to an LLM. Three rules govern what this panel
 * renders:
 *
 *   1. The engine's `reasoning` string is rendered verbatim. It names the real
 *      columns and statistics that fired the rule and is never paraphrased,
 *      truncated or line-clamped.
 *   2. Every state is stated honestly. Loading, a failing endpoint and "the
 *      rules found nothing" are three different answers.
 *   3. Nothing here mutates the pipeline. Accept / Edit columns hand the step
 *      dict up to `PipelineStudio`, which owns `steps` and the PATCH. Dismiss
 *      is local only.
 *
 * Layout: a collapsible card at the top of the canvas column. The list scrolls
 * inside the card so it never pushes the pipeline out of the viewport-fitting
 * workspace.
 */

import { useId, useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Check, ChevronDown, ChevronRight, Columns3, Lightbulb, RefreshCw, X } from 'lucide-react';
import { dataSourcesApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { InfoTooltip } from '@/components/ui/InfoTooltip';
import { getCategoryMeta } from './stepCategoryStyle';
import type { PipelineSpecStep, StepCard, StepRecommendation } from '@/api/types';

export interface RecommendationsPanelProps {
  /** `PipelineSpecRead.data_source_id`; `null` when no dataset is left to analyse. */
  dataSourceId: string | null;
  /** The supervised label, forwarded so the rules hold it out. */
  targetColumn?: string | null;
  /** Catalog cards by step id, used only for display names. */
  catalogById: Map<string, StepCard>;
  /** Append the recommendation's step to the pipeline and persist it. */
  onAccept: (step: PipelineSpecStep) => void;
  /** Append it and open the step config panel so the column scope can be adjusted. */
  onEditColumns: (step: PipelineSpecStep) => void;
  /** Ids of steps already in the pipeline; matching recommendations show as Added. */
  appliedStepIds?: string[];
  /** Hide recommendations whose step type this pipeline cannot use (e.g. time series). */
  allowStepType?: (type: string) => boolean;
  disabled?: boolean;
  className?: string;
}

export function RecommendationsPanel({
  dataSourceId,
  targetColumn,
  catalogById,
  onAccept,
  onEditColumns,
  appliedStepIds = [],
  allowStepType,
  disabled,
  className = '',
}: RecommendationsPanelProps) {
  const bodyId = useId();
  const query = useQuery({
    queryKey: ['data-sources', dataSourceId, 'recommendations', targetColumn ?? null],
    queryFn: () =>
      dataSourcesApi.recommendations(dataSourceId!, {
        target_column: targetColumn ?? undefined,
      }),
    enabled: !!dataSourceId,
    staleTime: 5 * 60 * 1000,
  });

  // Keyed by `rule`, not `step.id`: the engine mints a fresh uuid per step on
  // every call, so an id-keyed dismissal would come back on the next refetch.
  const [dismissedRules, setDismissedRules] = useState<string[]>([]);
  const [open, setOpen] = useState(true);

  const all = useMemo(
    () =>
      (query.data?.recommendations ?? []).filter(
        (r) => !allowStepType || allowStepType(r.step.type),
      ),
    [query.data, allowStepType],
  );
  const visible = useMemo(
    () => all.filter((r) => !dismissedRules.includes(r.rule)),
    [all, dismissedRules],
  );
  const heldOut = query.data?.target_column ?? null;

  const header = (
    <>
      <button
        type="button"
        aria-expanded={open}
        aria-controls={bodyId}
        onClick={() => setOpen((o) => !o)}
        className="flex min-w-0 flex-1 items-center gap-2 rounded-md text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500"
      >
        {open ? (
          <ChevronDown className="h-4 w-4 shrink-0 text-ink-400" aria-hidden />
        ) : (
          <ChevronRight className="h-4 w-4 shrink-0 text-ink-400" aria-hidden />
        )}
        <Lightbulb className="h-4 w-4 shrink-0 text-accent-600 dark:text-accent-400" aria-hidden />
        <span>Recommendations</span>
        {query.isSuccess && (
          <span className="font-normal text-ink-400">({visible.length})</span>
        )}
      </button>
      <InfoTooltip label="About recommendations">
        Rule-based suggestions computed from this dataset&rsquo;s profile. No model is trained
        and nothing is sent to an LLM.
      </InfoTooltip>
      {heldOut && (
        <span className="pill-neutral hidden text-[10px] sm:inline-flex">
          target <span className="ml-1 font-mono">{heldOut}</span> held out
        </span>
      )}
    </>
  );

  return (
    <Card header={header} className={className}>
      <div data-testid="recommendations-panel" id={bodyId} hidden={!open}>
        <div className="max-h-64 overflow-y-auto pr-1">
          {!dataSourceId ? (
            <p className="text-sm text-ink-500">
              No data source backs this pipeline&rsquo;s dataset, so there is nothing to analyse.
            </p>
          ) : query.isLoading ? (
            <p className="text-sm text-ink-500">Analysing the dataset&hellip;</p>
          ) : query.error ? (
            <div className="space-y-2">
              <p className="error">
                Could not load recommendations: {errorMessage(query.error)}
              </p>
              <Button icon={RefreshCw} onClick={() => query.refetch()}>
                Retry
              </Button>
            </div>
          ) : all.length === 0 ? (
            <p className="text-sm text-ink-500">
              No transformations recommended — the rules found no constant, ID-like,
              highly-correlated, missing-value, high-cardinality or outlier-heavy columns in
              this dataset. That is a clean bill of health, not a failure.
            </p>
          ) : visible.length === 0 ? (
            <div className="space-y-2">
              <p className="text-sm text-ink-500">
                All {all.length} recommendation{all.length === 1 ? '' : 's'} dismissed.
              </p>
              <Button onClick={() => setDismissedRules([])}>Show dismissed</Button>
            </div>
          ) : (
            <ul className="space-y-2.5">
              {visible.map((rec) => (
                <RecommendationItem
                  key={rec.rule}
                  rec={rec}
                  card={catalogById.get(rec.step.type)}
                  disabled={disabled}
                  applied={appliedStepIds.includes(rec.step.id)}
                  onAccept={() => onAccept(rec.step)}
                  onEditColumns={() => onEditColumns(rec.step)}
                  onDismiss={() => setDismissedRules((prev) => [...prev, rec.rule])}
                />
              ))}
            </ul>
          )}
        </div>
      </div>
    </Card>
  );
}

function RecommendationItem({
  rec,
  card,
  disabled,
  applied,
  onAccept,
  onEditColumns,
  onDismiss,
}: {
  rec: StepRecommendation;
  card?: StepCard;
  disabled?: boolean;
  applied?: boolean;
  onAccept: () => void;
  onEditColumns: () => void;
  onDismiss: () => void;
}) {
  const label = card?.name ?? rec.step.type;
  const meta = getCategoryMeta(card?.category ?? '');

  return (
    <li className="rounded-[10px] border border-ink-200 p-3 dark:border-ink-800">
      <div className="flex items-start gap-2">
        <span
          className={`flex h-6 w-6 shrink-0 items-center justify-center rounded ${meta.iconBg} ${meta.iconFg}`}
          aria-hidden
        >
          {meta.icon}
        </span>
        <div className="min-w-0 flex-1">
          <p className="text-sm font-medium text-ink-900 dark:text-ink-50">{label}</p>

          {rec.step.columns.length > 0 ? (
            <div className="mt-1 flex flex-wrap gap-1">
              {rec.step.columns.map((col) => (
                <span
                  key={col}
                  className="rounded bg-ink-100 px-1 py-0.5 font-mono text-[10px] text-ink-600 dark:bg-ink-800 dark:text-ink-400"
                >
                  {col}
                </span>
              ))}
            </div>
          ) : (
            <p className="mt-1 text-[11px] italic text-ink-500">Applies to every column.</p>
          )}

          {/* The engine's reasoning, verbatim. Do not clamp, truncate or rewrite. */}
          <p
            data-testid="recommendation-reason"
            className="mt-2 whitespace-pre-wrap break-words text-xs leading-relaxed text-ink-700 dark:text-ink-300"
          >
            {rec.reasoning}
          </p>

          <div className="mt-2 flex flex-wrap items-center gap-2">
            {applied ? (
              <span className="inline-flex items-center gap-1.5 rounded-[9px] border border-ink-200 px-2.5 py-1 text-xs font-medium text-ink-500 dark:border-ink-700">
                <Check className="h-4 w-4" aria-hidden />
                Added
              </span>
            ) : (
              <>
            <Button
              variant="primary"
              icon={Check}
              className="!px-2.5 !py-1 !text-xs"
              disabled={disabled}
              onClick={onAccept}
              aria-label={`Accept ${label}`}
            >
              Accept
            </Button>
            <Button
              icon={Columns3}
              className="!px-2.5 !py-1 !text-xs"
              disabled={disabled}
              onClick={onEditColumns}
              aria-label={`Edit columns for ${label}`}
            >
              Edit columns
            </Button>
              </>
            )}
            <Button
              variant="ghost"
              icon={X}
              className="!px-2.5 !py-1 !text-xs"
              disabled={disabled}
              onClick={onDismiss}
              aria-label={`Dismiss ${label}`}
            >
              Dismiss
            </Button>
            <span className="ml-auto font-mono text-[10px] text-ink-400">{rec.rule}</span>
          </div>
        </div>
      </div>
    </li>
  );
}
