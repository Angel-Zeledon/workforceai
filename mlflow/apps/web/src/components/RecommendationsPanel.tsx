/**
 * The deterministic recommendation engine, surfaced in the Pipeline Studio.
 *
 * `GET /data-sources/:id/recommendations` (engine rules in
 * `packages/engine/pycaret/steps/recommender.py`) is rule-based: no model is
 * trained and nothing is sent to an LLM. Three rules govern what this panel
 * renders:
 *
 *   1. The engine's reason (`reason_code` + `reason_params`, localised; the
 *      English `reasoning` is the fallback) names the real columns and
 *      statistics that fired the rule and is never summarised, truncated or
 *      line-clamped.
 *   2. Every state is stated honestly. Loading, a failing endpoint and "the
 *      rules found nothing" are three different answers.
 *   3. Nothing here mutates the pipeline. Accept / Edit columns hand the step
 *      dict up to `PipelineStudio`, which owns `steps` and the PATCH. Dismiss
 *      is a personal preference saved server-side
 *      (`/pipeline-specs/:id/recommendation-dismissals`, per user, spec family
 *      and data source), so it survives reloads and new spec versions.
 *
 * Layout: a collapsible card at the top of the canvas column. The list scrolls
 * inside the card so it never pushes the pipeline out of the viewport-fitting
 * workspace.
 */

import { useId, useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Trans, useTranslation } from 'react-i18next';
import { useCatalogLocalizer } from '@/i18n/hyperparams';
import { Check, ChevronDown, ChevronRight, Columns3, Lightbulb, RefreshCw, X } from 'lucide-react';
import { dataSourcesApi, pipelineSpecsApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { InfoTooltip } from '@/components/ui/InfoTooltip';
import { getCategoryMeta } from './stepCategoryStyle';
import { recommendationReasonText, recommendationRuleLabel } from './recommendationText';
import type {
  PipelineSpecStep,
  RecommendationDismissals,
  StepCard,
  StepRecommendation,
} from '@/api/types';

export interface RecommendationsPanelProps {
  /** `PipelineSpecRead.data_source_id`; `null` when no dataset is left to analyse. */
  dataSourceId: string | null;
  /** The spec being edited; dismissals are stored for its family and data source. */
  pipelineSpecId: string;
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
  /** Whether the card starts unfolded. */
  defaultOpen?: boolean;
  className?: string;
}

export function RecommendationsPanel({
  dataSourceId,
  pipelineSpecId,
  targetColumn,
  catalogById,
  onAccept,
  onEditColumns,
  appliedStepIds = [],
  allowStepType,
  disabled,
  defaultOpen = true,
  className = '',
}: RecommendationsPanelProps) {
  const { t } = useTranslation('runs');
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
  const queryClient = useQueryClient();
  const dismissalsKey = ['pipeline-specs', pipelineSpecId, 'recommendation-dismissals'];
  const dismissals = useQuery({
    queryKey: dismissalsKey,
    queryFn: () => pipelineSpecsApi.recommendationDismissals(pipelineSpecId),
    enabled: !!pipelineSpecId && !!dataSourceId,
  });
  // A failed load leaves nothing hidden: showing a dismissed recommendation
  // again is harmless, hiding one the user never dismissed is not.
  const dismissedRules = useMemo(() => dismissals.data?.rules ?? [], [dismissals.data]);

  // Optimistic: the card disappears (or comes back) at once; the server's
  // answer replaces the cache, and a failure rolls back and says so.
  const changeDismissals = useMutation({
    mutationFn: (change: { dismiss: string } | { restoreAll: true }) =>
      'dismiss' in change
        ? pipelineSpecsApi.dismissRecommendation(pipelineSpecId, change.dismiss)
        : pipelineSpecsApi.restoreRecommendations(pipelineSpecId),
    onMutate: async (change) => {
      await queryClient.cancelQueries({ queryKey: dismissalsKey });
      const previous = queryClient.getQueryData<RecommendationDismissals>(dismissalsKey);
      const rules = 'dismiss' in change ? [...(previous?.rules ?? []), change.dismiss] : [];
      queryClient.setQueryData<RecommendationDismissals>(dismissalsKey, {
        spec_family_id: previous?.spec_family_id ?? '',
        data_source_id: previous?.data_source_id ?? dataSourceId,
        rules,
      });
      return { previous };
    },
    onError: (_err, _change, context) => {
      queryClient.setQueryData(dismissalsKey, context?.previous);
    },
    onSuccess: (data) => {
      queryClient.setQueryData(dismissalsKey, data);
    },
  });
  const [open, setOpen] = useState(defaultOpen);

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
          <ChevronDown className="h-4 w-4 shrink-0 text-ink-500 dark:text-ink-400" aria-hidden />
        ) : (
          <ChevronRight className="h-4 w-4 shrink-0 text-ink-500 dark:text-ink-400" aria-hidden />
        )}
        <Lightbulb className="h-4 w-4 shrink-0 text-accent-600 dark:text-accent-400" aria-hidden />
        <span>{t('recommendations.title')}</span>
        {query.isSuccess && (
          <span className="font-normal text-ink-500 dark:text-ink-400">({visible.length})</span>
        )}
      </button>
      <InfoTooltip label={t('recommendations.infoAria')}>{t('recommendations.info')}</InfoTooltip>
      {heldOut && (
        <span className="pill-neutral hidden text-[10px] sm:inline-flex">
          <Trans
            t={t}
            i18nKey="recommendations.heldOut"
            values={{ column: heldOut }}
            components={{ c: <span className="mx-1 font-mono" /> }}
          />
        </span>
      )}
    </>
  );

  return (
    <Card
      header={header}
      className={`${className} ${open ? '' : '[&>[data-slot=body]]:hidden'}`}
    >
      <div data-testid="recommendations-panel" id={bodyId} hidden={!open}>
        <div>
          {changeDismissals.error && (
            <p role="alert" className="error mb-2">
              {t('recommendations.dismissError', {
                error: errorMessage(changeDismissals.error),
              })}
            </p>
          )}
          {!dataSourceId ? (
            <p className="text-sm text-ink-500 dark:text-ink-400">{t('recommendations.noSource')}</p>
          ) : query.isLoading ? (
            <p className="text-sm text-ink-500 dark:text-ink-400">{t('recommendations.loading')}</p>
          ) : query.error ? (
            <div className="space-y-2">
              <p className="error">
                {t('recommendations.loadError', { error: errorMessage(query.error) })}
              </p>
              <Button icon={RefreshCw} onClick={() => query.refetch()}>
                {t('actions.retry', { ns: 'common' })}
              </Button>
            </div>
          ) : all.length === 0 ? (
            <p className="text-sm text-ink-500 dark:text-ink-400">{t('recommendations.none')}</p>
          ) : visible.length === 0 ? (
            <div className="space-y-2">
              <p className="text-sm text-ink-500 dark:text-ink-400">
                {t('recommendations.allDismissed', { count: all.length })}
              </p>
              <Button
                onClick={() => changeDismissals.mutate({ restoreAll: true })}
                disabled={changeDismissals.isPending}
              >
                {t('recommendations.showDismissed')}
              </Button>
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
                  onDismiss={() => changeDismissals.mutate({ dismiss: rec.rule })}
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
  const { t } = useTranslation('runs');
  const { stepCard } = useCatalogLocalizer();
  const label = (card ? stepCard(card).name : undefined) ?? rec.step.type;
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
          <p
            data-testid="recommendation-rule"
            className="mt-0.5 text-[11px] text-ink-500 dark:text-ink-400"
          >
            {recommendationRuleLabel(rec, t)}
          </p>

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
            <p className="mt-1 text-[11px] italic text-ink-500 dark:text-ink-400">
              {t('recommendations.everyColumn')}
            </p>
          )}

          {/* The engine's reasoning in the reader's language (the English sentence is the
              fallback). Do not clamp, truncate or rewrite. */}
          <p
            data-testid="recommendation-reason"
            className="mt-2 whitespace-pre-wrap break-words text-xs leading-relaxed text-ink-700 dark:text-ink-300"
          >
            {recommendationReasonText(rec, t)}
          </p>

          <div className="mt-2 flex flex-wrap items-center gap-2">
            {applied ? (
              <span className="inline-flex items-center gap-1.5 rounded-[9px] border border-ink-200 px-2.5 py-1 text-xs font-medium text-ink-500 dark:text-ink-400 dark:border-ink-700">
                <Check className="h-4 w-4" aria-hidden />
                {t('recommendations.added')}
              </span>
            ) : (
              <>
            <Button
              variant="primary"
              icon={Check}
              className="!px-2.5 !py-1 !text-xs"
              disabled={disabled}
              onClick={onAccept}
              aria-label={t('recommendations.acceptAria', { step: label })}
            >
              {t('recommendations.accept')}
            </Button>
            <Button
              icon={Columns3}
              className="!px-2.5 !py-1 !text-xs"
              disabled={disabled}
              onClick={onEditColumns}
              aria-label={t('recommendations.editColumnsAria', { step: label })}
            >
              {t('recommendations.editColumns')}
            </Button>
              </>
            )}
            <Button
              variant="ghost"
              icon={X}
              className="!px-2.5 !py-1 !text-xs"
              disabled={disabled}
              onClick={onDismiss}
              aria-label={t('recommendations.dismissAria', { step: label })}
            >
              {t('recommendations.dismiss')}
            </Button>

          </div>
        </div>
      </div>
    </li>
  );
}
