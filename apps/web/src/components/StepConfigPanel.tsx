/**
 * Side panel for configuring the selected block: a param form generated
 * from `StepCard.param_schema` (same widget-per-`kind` principle as
 * `DynamicForm.tsx`, via `StepParamInput`) plus a column-scope picker —
 * which columns this step instance applies to, sourced from the
 * dataset's known columns and hinted (not hard-blocked; see design doc
 * §2.4) by `applicable_dtypes`.
 */

import { TriangleAlert, X } from 'lucide-react';
import { useId, useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import { useCatalogLocalizer } from '@/i18n/hyperparams';
import type { DatasetColumn } from '@/api/endpoints';
import type { PipelineSpecStep, StepCard } from '@/api/types';
import { stepParamKey, useHyperparamLocalizer } from '@/i18n/hyperparams';
import { StepParamInput } from './StepParamInput';
import { acceptedKinds, isKindCompatible } from './stepCompatibility';

export interface StepConfigPanelProps {
  step: PipelineSpecStep;
  card?: StepCard;
  datasetColumns: DatasetColumn[];
  modelIds?: string[];
  metricIds?: string[];
  onChangeParams: (params: Record<string, unknown>) => void;
  onChangeColumns: (columns: string[]) => void;
  onClose: () => void;
  disabled?: boolean;
}

export function StepConfigPanel({
  step,
  card,
  datasetColumns,
  modelIds,
  metricIds,
  onChangeParams,
  onChangeColumns,
  onClose,
  disabled,
}: StepConfigPanelProps) {
  const { t } = useTranslation('studio');
  const { stepCard } = useCatalogLocalizer();
  const localizedCard = card ? stepCard(card) : undefined;
  const fieldIdBase = useId();
  const localize = useHyperparamLocalizer();
  const columnNames = useMemo(() => datasetColumns.map((c) => c.name), [datasetColumns]);

  const matchesDtype = useMemo(() => {
    if (!card) return () => true;
    return (col: DatasetColumn) => isKindCompatible(card, col.kind, step.params);
  }, [card, step.params]);
  const acceptedList = useMemo(
    () => (card ? [...(acceptedKinds(card, step.params) ?? [])] : []),
    [card, step.params],
  );

  const grouped = useMemo(() => {
    const params = card?.param_schema ?? [];
    const byGroup = new Map<string, StepCard['param_schema']>();
    for (const p of params) {
      const bucket = byGroup.get(p.group) ?? [];
      bucket.push(p);
      byGroup.set(p.group, bucket);
    }
    return [...byGroup.entries()];
  }, [card]);

  function setParam(name: string, value: unknown) {
    onChangeParams({ ...step.params, [name]: value });
  }

  return (
    <div className="rounded-xl border border-ink-200 dark:border-ink-800 bg-white dark:bg-ink-900 flex flex-col overflow-hidden max-h-full min-h-0">
      <header className="shrink-0 px-4 py-3 border-b border-ink-200 dark:border-ink-800 flex items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="text-sm font-semibold text-ink-900 dark:text-ink-50 truncate">
            {localizedCard?.name ?? step.type}
          </p>
          {localizedCard?.description && (
            <p className="text-xs text-ink-500 dark:text-ink-400 mt-0.5">{localizedCard.description}</p>
          )}
        </div>
        <button
          type="button"
          aria-label={t('actions.close', { ns: 'common' })}
          onClick={onClose}
          className="h-6 w-6 rounded flex items-center justify-center text-ink-500 dark:text-ink-400 hover:text-ink-900 dark:hover:text-ink-50 hover:bg-ink-100 dark:hover:bg-ink-800 shrink-0"
        >
          <X size={14} aria-hidden />
        </button>
      </header>

      <div className="flex-1 min-h-0 overflow-y-auto px-4 py-4 space-y-5">
        {!card && (
          <p className="text-xs text-danger-600 bg-danger-50 dark:bg-danger-500/10 rounded px-2 py-1.5">
            {t('config.unknownStep', { type: step.type })}
          </p>
        )}

        {/* ── Columns this step applies to ── */}
        <section>
          <div className="flex items-center justify-between gap-2 mb-1.5">
            <h4 className="text-xs font-semibold text-ink-700 dark:text-ink-300">
              {t('config.columns')}
            </h4>
            <button
              type="button"
              disabled={disabled}
              onClick={() =>
                onChangeColumns(datasetColumns.filter(matchesDtype).map((c) => c.name))
              }
              className="text-[11px] text-accent-600 dark:text-accent-400 hover:underline disabled:opacity-50"
            >
              {t('config.selectAllMatching')}
            </button>
          </div>
          {columnNames.length === 0 ? (
            <p className="text-xs text-ink-500 dark:text-ink-400 italic">{t('config.noColumns')}</p>
          ) : (
            <ul className="space-y-1 max-h-48 overflow-y-auto">
              {datasetColumns.map((col) => {
                const checked = step.columns.includes(col.name);
                const mismatch = !matchesDtype(col);
                return (
                  <li key={col.name}>
                    <label className="flex items-center gap-2 text-xs">
                      <input
                        type="checkbox"
                        className="accent-accent-500"
                        checked={checked}
                        disabled={disabled}
                        onChange={() =>
                          onChangeColumns(
                            checked
                              ? step.columns.filter((c) => c !== col.name)
                              : [...step.columns, col.name],
                          )
                        }
                      />
                      <span className="font-mono text-ink-700 dark:text-ink-300">
                        {col.name}
                      </span>
                      <span
                        className={`px-1 py-0.5 rounded text-[10px] ${
                          mismatch
                            ? 'bg-warn-50 text-warn-700 dark:bg-warn-500/15 dark:text-warn-500'
                            : 'bg-ink-100 dark:bg-ink-800 text-ink-600 dark:text-ink-300'
                        }`}
                        title={
                          mismatch
                            ? t('config.dtypeMismatch', { dtypes: acceptedList.join('/') })
                            : undefined
                        }
                      >
                        {col.kind}
                        {mismatch && <TriangleAlert className="ml-1 inline h-3 w-3" aria-hidden />}
                      </span>
                    </label>
                  </li>
                );
              })}
            </ul>
          )}
        </section>

        {/* ── Params ── */}
        {grouped.length > 0 && (
          <section className="space-y-4">
            <h4 className="text-xs font-semibold text-ink-700 dark:text-ink-300">
              {t('config.parameters')}
            </h4>
            {grouped.map(([group, params]) => (
              <fieldset key={group} className="space-y-3">
                {group && (
                  <legend className="text-[11px] uppercase tracking-wider text-ink-500 dark:text-ink-400 font-semibold">
                    {group}
                  </legend>
                )}
                {params.map((p) => (
                  <div key={p.name}>
                    <label
                      htmlFor={p.kind === 'columns' ? undefined : `${fieldIdBase}-${p.name}`}
                      className="flex items-baseline gap-1.5 text-xs font-medium text-ink-700 dark:text-ink-300 mb-1"
                    >
                      <span>{p.name}</span>
                      {p.required && (
                        <span className="text-danger-500" aria-label={t('config.requiredAria')}>
                          *
                        </span>
                      )}
                    </label>
                    <StepParamInput
                      id={`${fieldIdBase}-${p.name}`}
                      param={p}
                      value={step.params[p.name] ?? p.default ?? null}
                      onChange={(v) => setParam(p.name, v)}
                      columns={columnNames}
                      modelIds={modelIds}
                      metricIds={metricIds}
                      disabled={disabled}
                    />
                    {p.description && (
                      <p className="mt-1 text-[11px] text-ink-500 dark:text-ink-400">
                        {localize(p, stepParamKey(step.type, p.name)).description}
                      </p>
                    )}
                  </div>
                ))}
              </fieldset>
            ))}
          </section>
        )}
      </div>
    </div>
  );
}
