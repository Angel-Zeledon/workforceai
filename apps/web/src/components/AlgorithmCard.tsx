import { useQuery } from '@tanstack/react-query';
import { ChevronDown, ChevronRight, SlidersHorizontal, Sparkles, X } from 'lucide-react';
import { useEffect, useId, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { describeApi } from '@/api/endpoints';
import type { ModelSelectionEntry, TaskType } from '@/api/types';
import { Button } from '@/components/ui/Button';
import { modelParamKey } from '@/i18n/hyperparams';
import { SegmentedControl } from '@/components/ui/SegmentedControl';
import { AlgorithmTuning } from './AlgorithmTuning';
import { ParameterField } from './ParameterField';
import { splitParameters, tuningDisabledReason } from './AlgorithmsStep.helpers';
import { HelpTip } from '@/components/ui/HelpTip';

export interface AlgorithmCardProps {
  task: TaskType;
  entry: ModelSelectionEntry;
  name: string;
  onChange: (next: ModelSelectionEntry) => void;
  onRemove: () => void;
  /** 422 detail attached to this model / one of its parameters. */
  error?: { message: string; param: string | null } | null;
  /** Read-only: every control is off. */
  disabled?: boolean;
  /** Shown under the header (the Transformations row). */
  recipe?: ReactNode;
}

export function AlgorithmCard({
  task,
  entry,
  name,
  onChange,
  onRemove,
  error,
  disabled,
  recipe,
}: AlgorithmCardProps) {
  const { t } = useTranslation('experiments');
  const [open, setOpen] = useState(true);
  const [showAdvanced, setShowAdvanced] = useState(false);
  const manual = entry.mode === 'manual';
  const bodyId = useId();
  const advancedId = useId();

  const card = useQuery({
    queryKey: ['describe', 'model', task, entry.id],
    queryFn: () => describeApi.model(task, entry.id),
    enabled: open,
    staleTime: Infinity,
  });

  const { primary, advanced } = splitParameters(card.data?.hyperparameters ?? []);
  const changed = Object.keys(entry.params).length;
  const tuningReason = tuningDisabledReason(
    task,
    card.data?.hyperparameters,
    entry,
    card.isError,
  );
  // A disabled row shows None, so a stale choice must not stay in the payload.
  useEffect(() => {
    if (tuningReason !== null && entry.tuning) {
      onChange({
        id: entry.id,
        ...(entry.recipe ? { recipe: entry.recipe } : {}),
        mode: entry.mode,
        params: entry.params,
      });
    }
  }, [tuningReason, entry, onChange]);

  // A 422 must be visible: open the card, and the Advanced section when the
  // offending parameter lives there.
  const errorParam = error?.param ?? null;
  const inAdvanced = errorParam !== null && advanced.some((p) => p.name === errorParam);
  const paramRendered =
    manual &&
    errorParam !== null &&
    (primary.some((p) => p.name === errorParam) || inAdvanced);
  useEffect(() => {
    if (error) setOpen(true);
  }, [error]);
  useEffect(() => {
    if (inAdvanced) setShowAdvanced(true);
  }, [inAdvanced]);

  const renderParam = (p: (typeof primary)[number]) => (
    <ParameterField
      key={p.name}
      param={p}
      helpKey={modelParamKey(task, entry.id, p.name)}
      hasValue={p.name in entry.params}
      value={entry.params[p.name]}
      error={error?.param === p.name ? error.message : null}
      onChange={(next) => {
        const params = { ...entry.params };
        if (next.set) params[p.name] = next.value;
        else delete params[p.name];
        onChange({ ...entry, params });
      }}
    />
  );

  return (
    <section
      aria-label={name}
      className="mb-2.5 rounded-xl border border-[#ececef] bg-white dark:border-ink-800 dark:bg-ink-900"
    >
      <fieldset disabled={disabled} className="contents">
      <header className="flex flex-wrap items-center gap-x-2.5 gap-y-2 px-3.5 py-3 text-sm font-semibold text-ink-900 dark:text-ink-50">
        <button
          type="button"
          aria-label={open ? t('algorithms.card.collapseAria', { name }) : t('algorithms.card.expandAria', { name })}
          aria-expanded={open}
          aria-controls={bodyId}
          onClick={() => setOpen((o) => !o)}
          className="text-ink-500 dark:text-ink-400 hover:text-ink-900 dark:hover:text-ink-50"
        >
          {open ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
        </button>
        <span className="min-w-0 flex-1 basis-28 break-words">{name}</span>
        <SegmentedControl
          aria-label={t('algorithms.card.modeAria', { name })}
          className="!p-0.5 !text-xs font-medium"
          value={entry.mode}
          onChange={(mode) => onChange({ ...entry, mode })}
          options={[
            { value: 'auto', label: t('algorithms.card.automatic') },
            { value: 'manual', label: t('algorithms.card.manual') },
          ]}
        />
        <HelpTip id="studio.paramMode" />
        <button
          type="button"
          aria-label={t('algorithms.card.removeAria', { name })}
          onClick={onRemove}
          className="text-ink-500 dark:text-ink-400 hover:text-ink-900 dark:hover:text-ink-50"
        >
          <X className="h-4 w-4" />
        </button>
      </header>
      {recipe}
      {error && !paramRendered && (
        <p role="alert" className="px-3.5 pb-2 text-xs text-danger-600 dark:text-danger-500">
          {error.message}
        </p>
      )}
      {open && (
        <>
        {(manual ? (
          <div id={bodyId} className="border-t border-[#f1f1f3] px-3.5 pb-3 pt-1.5 dark:border-ink-800">
            {card.isLoading && <p className="py-2 text-[13px] text-ink-500 dark:text-ink-400">{t('algorithms.card.loadingParams')}</p>}
            {card.error && (
              <p className="py-2 text-[13px] text-danger-600 dark:text-danger-500">{t('algorithms.card.loadParamsError')}</p>
            )}
            {primary.map(renderParam)}
            {advanced.length > 0 && (
              <>
                <button
                  type="button"
                  aria-expanded={showAdvanced}
                  aria-controls={advancedId}
                  onClick={() => setShowAdvanced((s) => !s)}
                  className="flex items-center gap-1.5 pt-1.5 text-[13px] text-accent-600 hover:text-accent-700 dark:text-accent-400 dark:hover:text-accent-300"
                >
                  <SlidersHorizontal className="h-4 w-4" aria-hidden />
                  {t('algorithms.card.advanced', { n: advanced.length })}
                </button>
                {showAdvanced && <div id={advancedId}>{advanced.map(renderParam)}</div>}
              </>
            )}
            {changed > 0 && (
              <div className="pt-2">
                <Button
                  variant="ghost"
                  className="!px-2 !py-1 !text-xs"
                  onClick={() => onChange({ ...entry, params: {} })}
                >
                  {t('algorithms.card.resetDefaults')}
                </Button>
              </div>
            )}
          </div>
        ) : (
          <div id={bodyId} className="flex items-center gap-2 border-t border-[#f1f1f3] px-3.5 py-[11px] text-[13px] text-ink-500 dark:text-ink-400 dark:border-ink-800">
            <Sparkles className="h-4 w-4 shrink-0" aria-hidden />
            {t('algorithms.card.usesDefaults')}
          </div>
        ))}
        <AlgorithmTuning
          name={name}
          entry={entry}
          onChange={onChange}
          disabledReason={tuningReason === null ? null : t(tuningReason)}
          smartAvailable={card.data?.tuning_methods?.includes('hpo') ?? false}
          limits={card.data?.tuning_limits}
          gridSizes={card.data?.tuning_grid?.sizes}
          hpoSpace={card.data?.hpo_space}
        />
        </>
      )}
      </fieldset>
    </section>
  );
}
