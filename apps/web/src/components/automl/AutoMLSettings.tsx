/**
 * How deep the algorithm search goes (Algorithms step): Quick, Autopilot,
 * Comprehensive or Manual, with a budget of models and minutes, early
 * stopping, and (yes/no models) what to do about a rare class. The account's
 * caps are shown next to the budgets, and a budget above a cap says it will
 * be cut, so nothing is changed silently.
 */

import { Gauge } from 'lucide-react';
import { useEffect, useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { automlApi, type AutomlLimits } from '@/api/automl';
import type { AutomlMode, ImbalanceMethod, ModelSelection, TaskType } from '@/api/types';
import { Card } from '@/components/ui/Card';
import { HelpTip, type HelpId } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { Switch } from '@/components/ui/Switch';
import { formatInteger } from '@/i18n/format';
import {
  DEFAULT_PATIENCE,
  hasSecondStage,
  isCut,
  MODES,
  modeOf,
  parseBudget,
  samplePercent,
  showsImbalance,
  withAutoml,
  withImbalance,
} from './automl.helpers';

const help = (key: string) => `automl.${key}` as HelpId;
const METHODS: ImbalanceMethod[] = ['none', 'class_weight', 'oversample', 'smote', 'undersample'];

export interface AutoMLSettingsProps {
  task: TaskType;
  selection: ModelSelection;
  onChange: (next: ModelSelection) => void;
  /** Workspace whose account caps apply. */
  workspaceId?: string | null;
  disabled?: boolean;
}

export function AutoMLSettings({ task, selection, onChange, workspaceId, disabled }: AutoMLSettingsProps) {
  const { t } = useTranslation('automl');
  const modelsId = useId();
  const minutesId = useId();
  const imbalanceId = useId();
  // Plain state, not a query client: the editor (and its tests) render this without a provider.
  const [caps, setCaps] = useState<AutomlLimits | undefined>(undefined);
  useEffect(() => {
    let live = true;
    automlApi
      .limits({ workspaceId })
      .then((l) => live && setCaps(l))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [workspaceId]);
  const mode = modeOf(selection);
  const settings = selection.automl ?? { mode };
  const [bad, setBad] = useState<Record<string, boolean>>({});
  const staged = hasSecondStage(task);
  const stop = settings.early_stopping ?? null;

  const setMode = (m: AutomlMode) => onChange(withAutoml(selection, { ...settings, mode: m }));
  const budget = (field: 'max_models' | 'max_minutes', raw: string, lo: number, hi: number) => {
    const v = parseBudget(raw, lo, hi);
    setBad((b) => ({ ...b, [field]: v === 'invalid' }));
    if (v === 'invalid') return;
    onChange(
      withAutoml(selection, field === 'max_models' ? { ...settings, max_models: v } : { ...settings, max_minutes: v }),
    );
  };

  const modeDetail = (m: AutomlMode): string => {
    if (m === 'autopilot' && !staged) return t('mode.autopilot.detailOneStage');
    return t(`mode.${m}.detail`, {
      sample: samplePercent(caps),
      top: caps?.search.autopilot_top ?? 4,
      topAll: caps?.search.comprehensive_top ?? 5,
    });
  };

  return (
    <Card
      className="mb-3"
      header={
        <>
          <Gauge className="h-4 w-4 text-accent-600 dark:text-accent-400" aria-hidden />
          <span className="inline-flex items-center gap-1">
            {t('title')}
            <HelpTip id={help('mode')} />
          </span>
        </>
      }
    >
      <div role="group" aria-label={t('title')} className="grid grid-cols-1 gap-2 sm:grid-cols-2 xl:grid-cols-4">
        {MODES.map((m) => {
          const on = m === mode;
          return (
            <button
              key={m}
              type="button"
              aria-pressed={on}
              disabled={disabled}
              data-testid={`automl-mode-${m}`}
              onClick={() => setMode(m)}
              className={`rounded-[10px] border px-3 py-2.5 text-left text-[12.5px] transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 disabled:cursor-not-allowed disabled:opacity-50 ${
                on
                  ? 'border-accent-500 bg-accent-50 dark:border-accent-500 dark:bg-accent-950/40'
                  : 'border-ink-200 bg-white hover:border-accent-400 dark:border-ink-700 dark:bg-ink-900'
              }`}
            >
              <span className="block text-[13px] font-semibold text-ink-900 dark:text-ink-50">{t(`mode.${m}.name`)}</span>
              <span className="mt-0.5 block text-ink-600 dark:text-ink-300">{modeDetail(m)}</span>
            </button>
          );
        })}
      </div>
      {mode === 'manual' && <p className="mt-2 text-[12px] text-ink-500 dark:text-ink-400">{t('manualNote')}</p>}
      {mode !== 'manual' && <p className="mt-2 text-[12px] text-ink-500 dark:text-ink-400">{t('pickedNote')}</p>}

      <div className="mt-3 flex flex-wrap items-start gap-x-6 gap-y-3 text-[13px]">
        <div className="flex flex-col gap-1">
          <span className="flex items-center gap-1.5">
            <label htmlFor={modelsId} className="font-medium text-ink-700 dark:text-ink-200">
              {t('budget.models')}
            </label>
            <HelpTip id={help('budgetModels')} />
            <input
              id={modelsId}
              inputMode="numeric"
              className="w-20 rounded-lg border border-ink-200 bg-white px-2 py-1 text-[13px] dark:border-ink-700 dark:bg-ink-900"
              defaultValue={settings.max_models ?? ''}
              placeholder={caps?.max_models.cap != null ? formatInteger(caps.max_models.cap) : t('budget.none')}
              disabled={disabled}
              aria-invalid={bad.max_models || undefined}
              onBlur={(e) => budget('max_models', e.target.value, caps?.max_models.min ?? 1, caps?.max_models.max ?? 100)}
            />
          </span>
          {isCut(settings.max_models, caps?.max_models.cap ?? null) && (
            <span className="text-[12px] text-ink-500 dark:text-ink-400" data-testid="cap-models">
              {t('budget.cutTo', { value: formatInteger(caps?.max_models.cap) })}
            </span>
          )}
        </div>
        <div className="flex flex-col gap-1">
          <span className="flex items-center gap-1.5">
            <label htmlFor={minutesId} className="font-medium text-ink-700 dark:text-ink-200">
              {t('budget.minutes')}
            </label>
            <HelpTip id={help('budgetMinutes')} />
            <input
              id={minutesId}
              inputMode="numeric"
              className="w-20 rounded-lg border border-ink-200 bg-white px-2 py-1 text-[13px] dark:border-ink-700 dark:bg-ink-900"
              defaultValue={settings.max_minutes ?? ''}
              placeholder={caps?.max_minutes.cap != null ? formatInteger(caps.max_minutes.cap) : t('budget.none')}
              disabled={disabled}
              aria-invalid={bad.max_minutes || undefined}
              onBlur={(e) => budget('max_minutes', e.target.value, caps?.max_minutes.min ?? 1, caps?.max_minutes.max ?? 1440)}
            />
          </span>
          {isCut(settings.max_minutes, caps?.max_minutes.cap ?? null) && (
            <span className="text-[12px] text-ink-500 dark:text-ink-400" data-testid="cap-minutes">
              {t('budget.cutTo', { value: formatInteger(caps?.max_minutes.cap) })}
            </span>
          )}
        </div>
        <div className="flex items-center gap-1.5">
          <Switch
            aria-label={t('earlyStop.label')}
            checked={stop != null}
            disabled={disabled}
            onChange={(on) =>
              onChange(
                withAutoml(selection, {
                  ...settings,
                  early_stopping: on ? { patience: DEFAULT_PATIENCE, min_delta: 0 } : null,
                }),
              )
            }
          />
          <span className="font-medium text-ink-700 dark:text-ink-200">
            {t('earlyStop.label')}
          </span>
          <HelpTip id={help('earlyStop')} />
          {stop && (
            <>
              <input
                aria-label={t('earlyStop.patience')}
                inputMode="numeric"
                className="w-14 rounded-lg border border-ink-200 bg-white px-2 py-1 text-[13px] dark:border-ink-700 dark:bg-ink-900"
                defaultValue={stop.patience}
                disabled={disabled}
                onBlur={(e) => {
                  const lo = caps?.early_stopping.patience_min ?? 2;
                  const hi = caps?.early_stopping.patience_max ?? 20;
                  const v = parseBudget(e.target.value, lo, hi);
                  setBad((b) => ({ ...b, patience: v === 'invalid' || v === null }));
                  if (v === 'invalid' || v === null) return;
                  onChange(withAutoml(selection, { ...settings, early_stopping: { ...stop, patience: v } }));
                }}
              />
              <span className="text-ink-600 dark:text-ink-300">{t('earlyStop.models')}</span>
            </>
          )}
        </div>
      </div>
      {bad.max_models || bad.max_minutes || bad.patience ? (
        <p role="alert" className="mt-2 text-[12px] text-danger-600 dark:text-danger-500">
          {t('budget.invalid', {
            models: formatInteger(caps?.max_models.max ?? 100),
            minutes: formatInteger(caps?.max_minutes.max ?? 1440),
          })}
        </p>
      ) : null}

      {showsImbalance(task) && (
        <div className="mt-3 flex flex-wrap items-center gap-1.5 text-[13px]">
          <label htmlFor={imbalanceId} className="font-medium text-ink-700 dark:text-ink-200">
            {t('imbalance.label')}
          </label>
          <HelpTip id={help('imbalance')} />
          <Select
            id={imbalanceId}
            className="w-56 max-w-full"
            value={selection.imbalance?.method ?? 'none'}
            disabled={disabled}
            onChange={(m) => onChange(withImbalance(selection, { method: m as ImbalanceMethod }))}
            options={METHODS.map((m) => ({ value: m, label: t(`imbalance.method.${m}`) }))}
          />
        </div>
      )}
    </Card>
  );
}
