/**
 * The settings of one step: one control per parameter of its catalogue card,
 * each with its "?" help (meaning and default), localized errors and a reset.
 *
 * Two steps get friendlier controls: renaming shows one "new name" field per
 * column, and imputation leaves its strategy out (the operation itself says
 * how the gaps are filled) and shows the fill value only when it is used.
 */

import { useId } from 'react';
import { CircleAlert, RotateCcw } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import type { StepCard, StepParameterCard } from '@/api/types';
import { stepParamKey, useHyperparamLocalizer } from '@/i18n/hyperparams';
import { InfoTooltip } from '@/components/ui/InfoTooltip';
import { buttonClass } from '@/components/ui/buttonStyles';
import { StepParamInput } from './StepParamInput';
import { defaultParams, formatDefault, type ParamError } from './stepWizard.helpers';

export interface StepParamsFormProps {
  card: StepCard | undefined;
  params: Record<string, unknown>;
  errors: Record<string, ParamError>;
  /** Columns the step works on (rename: one field each). */
  stepColumns: string[];
  /** Columns a column-valued setting may point at. */
  columns: string[];
  modelIds?: string[];
  metricIds?: string[];
  disabled?: boolean;
  onChange: (params: Record<string, unknown>) => void;
}

function shownParams(
  card: StepCard | undefined,
  params: Record<string, unknown>,
): StepParameterCard[] {
  const schema = card?.param_schema ?? [];
  if (card?.id !== 'imputation') return schema;
  return schema.filter(
    (p) =>
      p.name !== 'strategy' && (p.name !== 'fill_value' || params.strategy === 'constant'),
  );
}

/** Settings to fall back to; the operation's own choice is kept. */
function resetTo(card: StepCard, params: Record<string, unknown>): Record<string, unknown> {
  return card.id === 'imputation' ? { strategy: params.strategy } : defaultParams(card);
}

export function StepParamsForm({
  card,
  params,
  errors,
  stepColumns,
  columns,
  modelIds,
  metricIds,
  disabled,
  onChange,
}: StepParamsFormProps) {
  const { t } = useTranslation('studio');
  const uid = useId();
  const localize = useHyperparamLocalizer();

  if (card?.id === 'rename_columns') {
    const mapping = (params.mapping ?? {}) as Record<string, unknown>;
    return (
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        {stepColumns.map((name) => (
          <label key={name} className="block">
            <span className="mb-1 block text-[12.5px] font-medium text-ink-800 dark:text-ink-100">
              {stepColumns.length === 1
                ? t('stepForm.params.newName')
                : t('stepForm.params.newNameFor', { name })}
            </span>
            <input
              type="text"
              className="input font-mono text-[13px]"
              value={typeof mapping[name] === 'string' ? (mapping[name] as string) : name}
              disabled={disabled}
              onChange={(e) =>
                onChange({ ...params, mapping: { ...mapping, [name]: e.target.value } })
              }
            />
          </label>
        ))}
      </div>
    );
  }

  const shown = shownParams(card, params);
  if (shown.length === 0) {
    return (
      <p className="text-[13px] text-ink-500 dark:text-ink-400">{t('stepForm.params.none')}</p>
    );
  }
  const byGroup = new Map<string, StepParameterCard[]>();
  for (const p of shown) byGroup.set(p.group, [...(byGroup.get(p.group) ?? []), p]);

  return (
    <div>
      <div className="space-y-5">
        {[...byGroup.entries()].map(([group, ps]) => (
          <fieldset key={group || '_'} className="space-y-4">
            {group && (
              <legend className="mb-2 text-[12px] font-semibold text-ink-600 dark:text-ink-300">
                {group}
              </legend>
            )}
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              {ps.map((p) => {
                const id = `${uid}-${p.name}`;
                const errId = `${id}-err`;
                const err = errors[p.name];
                const desc = card
                  ? localize(p, stepParamKey(card.id, p.name)).description
                  : p.description;
                const def = formatDefault(p);
                const wide = p.kind === 'columns' || p.kind === 'list';
                return (
                  <div key={p.name} className={wide ? 'sm:col-span-2' : ''}>
                    <div className="mb-1 flex items-center gap-1.5">
                      <label
                        htmlFor={p.kind === 'columns' ? undefined : id}
                        className="font-mono text-[12.5px] font-medium text-ink-800 dark:text-ink-100"
                      >
                        {p.name}
                      </label>
                      {p.required && (
                        <span
                          className="text-danger-500"
                          aria-label={t('stepForm.params.requiredAria')}
                        >
                          *
                        </span>
                      )}
                      <InfoTooltip label={t('stepForm.params.aboutParam', { name: p.name })}>
                        <span className="block">
                          {desc || t('stepForm.params.noDescription')}
                        </span>
                        <span className="mt-1 block font-medium">
                          {def !== null
                            ? t('stepForm.params.default', { value: def })
                            : t('stepForm.params.noDefault')}
                        </span>
                      </InfoTooltip>
                    </div>
                    <StepParamInput
                      id={id}
                      param={p}
                      value={p.name in params ? params[p.name] : (p.default ?? null)}
                      onChange={(v) => onChange({ ...params, [p.name]: v })}
                      columns={columns}
                      modelIds={modelIds}
                      metricIds={metricIds}
                      disabled={disabled}
                      invalid={!!err}
                      describedBy={err ? errId : undefined}
                    />
                    {card?.id === 'imputation' && p.name === 'fill_value' && (
                      <p className="hint mt-1">{t('stepForm.params.fillHint')}</p>
                    )}
                    {err && (
                      <p
                        id={errId}
                        className="mt-1 flex items-center gap-1 text-[12px] text-danger-700 dark:text-danger-400"
                      >
                        <CircleAlert size={12} aria-hidden />
                        {t(`stepForm.params.errors.${err.key}`, err.values ?? {})}
                      </p>
                    )}
                  </div>
                );
              })}
            </div>
          </fieldset>
        ))}
      </div>
      <button
        type="button"
        disabled={disabled}
        onClick={() => card && onChange(resetTo(card, params))}
        className={buttonClass('ghost', '-ml-2 mt-3 !px-2 !text-[12.5px]')}
      >
        <RotateCcw size={13} aria-hidden />
        {t('stepForm.params.reset')}
      </button>
    </div>
  );
}
