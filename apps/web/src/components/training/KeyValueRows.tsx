/**
 * Editable name / value rows (hyperparameters, environment variables). Stacks
 * on narrow screens; each row has its own remove button and error line.
 */
import type { ReactNode } from 'react';
import { Plus, Trash2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import type { KeyValueRow } from './trainingForm.helpers';

export interface KeyValueRowsProps {
  /** Prefix of the inputs' ids (`hp` -> `hp-key-0`). */
  idPrefix: string;
  legend: ReactNode;
  hint?: ReactNode;
  rows: KeyValueRow[];
  onChange: (rows: KeyValueRow[]) => void;
  /** Error text per row index. */
  errorFor: (index: number) => string | null;
  keyPlaceholder?: string;
  valuePlaceholder?: string;
}

export function KeyValueRows({
  idPrefix,
  legend,
  hint,
  rows,
  onChange,
  errorFor,
  keyPlaceholder,
  valuePlaceholder,
}: KeyValueRowsProps) {
  const { t } = useTranslation('training');
  const set = (i: number, patch: Partial<KeyValueRow>) =>
    onChange(rows.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  return (
    <fieldset className="space-y-2">
      <legend className="field">{legend}</legend>
      {hint ? <p className="hint -mt-1">{hint}</p> : null}
      {rows.map((r, i) => {
        const err = errorFor(i);
        return (
          <div key={i} className="space-y-1">
            <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
              <label className="sr-only" htmlFor={`${idPrefix}-key-${i}`}>
                {t('form.key')}
              </label>
              <input
                id={`${idPrefix}-key-${i}`}
                className="input font-mono sm:w-56"
                value={r.key}
                placeholder={keyPlaceholder ?? t('form.key')}
                aria-invalid={err ? true : undefined}
                onChange={(e) => set(i, { key: e.target.value })}
              />
              <label className="sr-only" htmlFor={`${idPrefix}-value-${i}`}>
                {t('form.value')}
              </label>
              <input
                id={`${idPrefix}-value-${i}`}
                className="input min-w-0 flex-1 font-mono"
                value={r.value}
                placeholder={valuePlaceholder ?? t('form.value')}
                onChange={(e) => set(i, { value: e.target.value })}
              />
              <button
                type="button"
                className="btn-ghost self-end sm:self-auto"
                aria-label={t('form.removeRow', { n: i + 1 })}
                onClick={() => onChange(rows.filter((_, j) => j !== i))}
              >
                <Trash2 size={14} aria-hidden />
              </button>
            </div>
            {err ? <p className="error">{err}</p> : null}
          </div>
        );
      })}
      <button type="button" className="btn-secondary text-xs" onClick={() => onChange([...rows, { key: '', value: '' }])}>
        <Plus size={13} aria-hidden /> {t('form.addRow')}
      </button>
    </fieldset>
  );
}
