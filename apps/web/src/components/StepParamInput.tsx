/**
 * Kind-dispatch widget for a single `StepParameterCard` — the Pipeline
 * Studio analogue of `DynamicForm.tsx`'s `ParamInput`.
 *
 * Kept as its own component (not folded into `ParamInput`) because the
 * kind vocabularies differ: step params add `list`, `columns`, `model_id`,
 * `metric_id`, `unknown` on top of the setup-params vocabulary. The
 * dispatch *pattern* — a switch on `param.kind`, one case per widget,
 * nothing hardcoded about parameter names — is identical on purpose.
 */

import { X } from 'lucide-react';
import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { StepParameterCard } from '@/api/types';

export interface StepParamInputProps {
  param: StepParameterCard;
  value: unknown;
  onChange: (value: unknown) => void;
  /** Dataset columns — drives `column` / `columns` kinds. */
  columns?: string[];
  /** Model ids available for the pipeline's task — drives `model_id`. */
  modelIds?: string[];
  /** Metric ids available for the pipeline's task — drives `metric_id`. */
  metricIds?: string[];
  disabled?: boolean;
  /** Id for the main control, so a parent `<label htmlFor>` can name it. */
  id?: string;
  /** Marks the control invalid and points it at its error / help text. */
  invalid?: boolean;
  describedBy?: string;
}

export function StepParamInput({
  param,
  value,
  onChange,
  columns,
  modelIds,
  metricIds,
  disabled,
  id: idProp,
  invalid,
  describedBy,
}: StepParamInputProps) {
  const { t } = useTranslation('studio');
  const autoId = useId();
  const id = idProp ?? autoId;
  const a11y = {
    'aria-invalid': invalid || undefined,
    'aria-describedby': describedBy || undefined,
  };

  switch (param.kind) {
    case 'bool': {
      const checked = Boolean(value);
      return (
        <button
          id={id}
          {...a11y}
          type="button"
          role="switch"
          aria-checked={checked}
          onClick={() => onChange(!checked)}
          disabled={disabled}
          className={`relative inline-flex h-5 w-9 items-center rounded-full transition-colors flex-shrink-0 ${
            checked ? 'bg-accent-500' : 'bg-ink-200 dark:bg-ink-700'
          } disabled:opacity-50`}
        >
          <span
            className={`inline-block h-4 w-4 transform rounded-full bg-white shadow transition-transform ${
              checked ? 'translate-x-4' : 'translate-x-0.5'
            }`}
          />
        </button>
      );
    }

    case 'int':
    case 'float': {
      const num = value === '' || value === null || value === undefined ? '' : String(value);
      const step = param.kind === 'int' ? 1 : 0.01;
      return (
        <input
          id={id}
          {...a11y}
          type="number"
          className="input"
          value={num}
          min={param.minimum ?? undefined}
          max={param.maximum ?? undefined}
          step={step}
          onChange={(e) => {
            const raw = e.target.value;
            if (raw === '') {
              onChange(null);
              return;
            }
            const n = param.kind === 'int' ? parseInt(raw, 10) : parseFloat(raw);
            onChange(Number.isNaN(n) ? raw : n);
          }}
          disabled={disabled}
          required={param.required}
        />
      );
    }

    case 'enum': {
      const sel = value == null ? '' : String(value);
      return (
        <select
          id={id}
          {...a11y}
          className="input"
          value={sel}
          onChange={(e) => onChange(e.target.value || null)}
          disabled={disabled}
          required={param.required}
        >
          {!param.required && <option value="">{t('paramInput.none')}</option>}
          {(param.choices ?? []).map((c) => (
            <option key={c} value={c}>
              {c}
            </option>
          ))}
        </select>
      );
    }

    case 'column': {
      const sel = value == null ? '' : String(value);
      if (!columns || columns.length === 0) {
        return (
          <input
            id={id}
          {...a11y}
            type="text"
            className="input"
            placeholder={t('paramInput.columnPlaceholder')}
            value={sel}
            onChange={(e) => onChange(e.target.value || null)}
            disabled={disabled}
            required={param.required}
          />
        );
      }
      return (
        <select
          id={id}
          {...a11y}
          className="input"
          value={sel}
          onChange={(e) => onChange(e.target.value || null)}
          disabled={disabled}
          required={param.required}
        >
          {!param.required && <option value="">{t('paramInput.none')}</option>}
          {columns.map((c) => (
            <option key={c} value={c}>
              {c}
            </option>
          ))}
        </select>
      );
    }

    case 'columns': {
      const selected = Array.isArray(value) ? (value as string[]) : [];
      if (!columns || columns.length === 0) {
        return <p className="text-xs text-ink-500 dark:text-ink-400 italic">{t('paramInput.noColumns')}</p>;
      }
      return (
        <fieldset className="flex flex-wrap gap-x-4 gap-y-1.5" {...a11y}>
          <legend className="sr-only">{param.name}</legend>
          {columns.map((c) => {
            const checked = selected.includes(c);
            return (
              <label
                key={c}
                className="inline-flex items-center gap-1.5 text-xs text-ink-700 dark:text-ink-300"
              >
                <input
                  type="checkbox"
                  className="accent-accent-500"
                  checked={checked}
                  disabled={disabled}
                  onChange={() =>
                    onChange(
                      checked ? selected.filter((s) => s !== c) : [...selected, c],
                    )
                  }
                />
                <span className="font-mono">{c}</span>
              </label>
            );
          })}
        </fieldset>
      );
    }

    case 'model_id': {
      const sel = value == null ? '' : String(value);
      return (
        <select
          id={id}
          {...a11y}
          className="input"
          value={sel}
          onChange={(e) => onChange(e.target.value || null)}
          disabled={disabled}
          required={param.required}
        >
          {!param.required && <option value="">{t('paramInput.none')}</option>}
          {(modelIds ?? []).map((m) => (
            <option key={m} value={m}>
              {m}
            </option>
          ))}
        </select>
      );
    }

    case 'metric_id': {
      const sel = value == null ? '' : String(value);
      return (
        <select
          id={id}
          {...a11y}
          className="input"
          value={sel}
          onChange={(e) => onChange(e.target.value || null)}
          disabled={disabled}
          required={param.required}
        >
          {!param.required && <option value="">{t('paramInput.none')}</option>}
          {(metricIds ?? []).map((m) => (
            <option key={m} value={m}>
              {m}
            </option>
          ))}
        </select>
      );
    }

    case 'list': {
      return (
        <ListParamEditor
          id={id}
          value={Array.isArray(value) ? (value as unknown[]) : []}
          onChange={onChange}
          disabled={disabled}
        />
      );
    }

    case 'string':
    case 'unknown':
    default: {
      const sel = value == null ? '' : String(value);
      return (
        <input
          id={id}
          {...a11y}
          type="text"
          className="input"
          value={sel}
          onChange={(e) => onChange(e.target.value || null)}
          disabled={disabled}
          required={param.required}
        />
      );
    }
  }
}

// ─── list kind: free-form tag editor ──────────────────────────────

function ListParamEditor({
  id,
  value,
  onChange,
  disabled,
}: {
  id: string;
  value: unknown[];
  onChange: (v: unknown[]) => void;
  disabled?: boolean;
}) {
  const { t } = useTranslation('studio');
  const [draft, setDraft] = useState('');

  function commitDraft() {
    const trimmed = draft.trim();
    if (!trimmed) return;
    onChange([...value, trimmed]);
    setDraft('');
  }

  return (
    <div className="space-y-1.5">
      <div className="flex items-center gap-1.5">
        <input
          id={id}
          type="text"
          className="input text-sm"
          value={draft}
          placeholder={t('paramInput.listPlaceholder')}
          disabled={disabled}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' || e.key === ',') {
              e.preventDefault();
              commitDraft();
            }
          }}
        />
        <button
          type="button"
          className="btn-secondary text-xs"
          disabled={disabled || !draft.trim()}
          onClick={commitDraft}
        >
          {t('actions.add', { ns: 'common' })}
        </button>
      </div>
      {value.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {value.map((v, i) => (
            <span
              key={`${i}-${String(v)}`}
              className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-ink-100 dark:bg-ink-800 text-[11px] font-mono text-ink-700 dark:text-ink-300"
            >
              {String(v)}
              <button
                type="button"
                aria-label={t('paramInput.removeValue', { value: String(v) })}
                disabled={disabled}
                onClick={() => onChange(value.filter((_, idx) => idx !== i))}
                className="text-ink-500 dark:text-ink-400 hover:text-danger-500"
              >
                <X className="h-3 w-3" aria-hidden />
              </button>
            </span>
          ))}
        </div>
      )}
    </div>
  );
}
