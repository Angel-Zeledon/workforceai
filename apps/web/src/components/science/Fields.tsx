/** One input per catalog param kind (number, text, choice, column, file, json, ...). Tables are in `TableField`. */
import { useId } from 'react';
import { useTranslation } from 'react-i18next';
import type { ToolParam } from '@/api/science';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { CatalogHelp, FieldLabel } from './CatalogHelp';
import { MAX_FILE_BYTES, type FieldError, type FileState, type TableState } from './formState';
import { langOf, loc } from './localized';
import { INPUT } from './styles';
import { TableField } from './TableField';

function readBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result).split(',')[1] ?? '');
    r.onerror = () => reject(r.error);
    r.readAsDataURL(file);
  });
}

export interface FieldProps {
  wsId: string;
  param: ToolParam;
  value: unknown;
  onChange: (v: unknown) => void;
  error?: FieldError;
  disabled?: boolean;
  /** Column names offered to a `column` param (from its table). */
  columns: string[];
  /** Column names of the dataset picked in a `table` param. */
  datasetColumns?: string[];
}

export function ParamField(props: FieldProps) {
  const { param: p, value, onChange, error, disabled, columns } = props;
  const { t, i18n } = useTranslation('science');
  const lang = langOf(i18n.language);
  const id = useId();
  const label = loc(p.label, lang);
  const unit = p.unit ? <span className="text-xs text-ink-500 dark:text-ink-400">({p.unit})</span> : null;
  const err = error ? (
    <p className="mt-1 text-xs text-danger-600 dark:text-danger-400" role="alert">
      {t(`form.errors.${error.key}`, { min: error.min, max: error.max, mb: MAX_FILE_BYTES / 1024 / 1024 })}
    </p>
  ) : null;
  const head = <FieldLabel htmlFor={id} label={label} help={p.help} required={p.required} extra={unit} />;
  const invalid = error ? true : undefined;

  if (p.kind === 'bool') {
    return (
      <div>
        <div className="flex items-center gap-2">
          <input id={id} type="checkbox" checked={value === true} disabled={disabled} onChange={(e) => onChange(e.target.checked)} className="h-4 w-4 rounded border-ink-300" />
          <label htmlFor={id} className="text-[13px] font-semibold">
            {label}
          </label>
          <FieldLabelHelp param={p} label={label} />
        </div>
      </div>
    );
  }
  if (p.kind === 'table') {
    return (
      <TableField
        {...props}
        id={id}
        head={head}
        error={err}
        value={value as TableState}
        datasetColumns={props.datasetColumns}
      />
    );
  }
  if (p.kind === 'choice') {
    return (
      <div>
        {head}
        <Select
          id={id}
          value={String(value ?? '')}
          disabled={disabled}
          onChange={onChange}
          options={[
            ...(p.required ? [] : [{ value: '', label: t('form.none') }]),
            ...(p.choices ?? []).map((c) => ({ value: String(c.value), label: loc(c.label, lang) })),
          ]}
        />
        {err}
      </div>
    );
  }
  if (p.kind === 'column') {
    const names = columns;
    if (p.multi) {
      const picked = (value as string[]) ?? [];
      return (
        <fieldset>
          <legend className="sr-only">{label}</legend>
          <div className="mb-1 flex items-center gap-1">
            <span className="text-[13px] font-semibold">{label}</span>
            <FieldLabelHelp param={p} label={label} />
          </div>
          {names.length === 0 ? (
            <p className="text-xs text-ink-500 dark:text-ink-400">{t('form.noColumns')}</p>
          ) : (
            <div className="flex flex-wrap gap-x-4 gap-y-1">
              {names.map((n) => (
                <label key={n} className="inline-flex items-center gap-1.5 text-[13px]">
                  <input
                    type="checkbox"
                    disabled={disabled}
                    checked={picked.includes(n)}
                    onChange={(e) => onChange(e.target.checked ? [...picked, n] : picked.filter((x) => x !== n))}
                  />
                  {n}
                </label>
              ))}
            </div>
          )}
          {err}
        </fieldset>
      );
    }
    return (
      <div>
        {head}
        <Select
          id={id}
          value={String(value ?? '')}
          disabled={disabled}
          onChange={onChange}
          options={[{ value: '', label: names.length ? t('form.pickColumn') : t('form.noColumns') }, ...names.map((n) => ({ value: n, label: n }))]}
        />
        {err}
      </div>
    );
  }
  if (p.kind === 'file') {
    const f = value as FileState | null;
    return (
      <div>
        {head}
        <input
          id={id}
          type="file"
          disabled={disabled}
          className="block w-full text-[13px] file:mr-3 file:rounded-md file:border file:border-ink-200 file:bg-white file:px-2.5 file:py-1 file:text-[13px] dark:file:border-ink-700 dark:file:bg-ink-900"
          onChange={async (e) => {
            const file = e.target.files?.[0];
            if (!file) return onChange(null);
            // The size is kept even when too large so the field can show the error; the content is not read.
            if (file.size > MAX_FILE_BYTES) return onChange({ filename: file.name, content_b64: '', bytes: file.size } satisfies FileState);
            onChange({ filename: file.name, content_b64: await readBase64(file), bytes: file.size } satisfies FileState);
          }}
        />
        {f ? <p className="mt-1 text-xs text-ink-500 dark:text-ink-400">{t('form.fileLoaded', { name: f.filename, kb: Math.max(1, Math.round(f.bytes / 1024)) })}</p> : null}
        {err}
      </div>
    );
  }
  const area = p.kind === 'textarea' || p.kind === 'numbers' || p.kind === 'smiles' || p.kind === 'json';
  const mono = p.kind === 'expression' || p.kind === 'json' || p.kind === 'smiles';
  const common = {
    id,
    disabled,
    'aria-invalid': invalid,
    value: String(value ?? ''),
    className: `${INPUT} ${mono ? 'font-mono' : ''}`,
  };
  return (
    <div>
      {p.kind === 'expression' ? (
        <FieldLabel htmlFor={id} label={label} help={p.help} required={p.required} extra={<>{unit}<FormulaHint /></>} />
      ) : (
        head
      )}
      {area ? (
        <textarea
          {...common}
          rows={p.kind === 'json' ? 5 : 3}
          spellCheck={false}
          placeholder={p.kind === 'smiles' ? t('form.smilesPlaceholder') : p.kind === 'numbers' ? t('form.numbersPlaceholder') : undefined}
          onChange={(e) => onChange(e.target.value)}
        />
      ) : (
        <input
          {...common}
          type="text"
          inputMode={p.kind === 'number' || p.kind === 'integer' ? 'decimal' : undefined}
          spellCheck={false}
          autoComplete="off"
          onChange={(e) => onChange(e.target.value)}
        />
      )}
      {(p.min != null || p.max != null) && (p.kind === 'number' || p.kind === 'integer') ? (
        <p className="mt-0.5 text-[11px] text-ink-500 dark:text-ink-400">
          {p.min != null && p.max != null ? t('form.range', { min: p.min, max: p.max }) : p.min != null ? t('form.minOnly', { min: p.min }) : t('form.maxOnly', { max: p.max })}
        </p>
      ) : null}
      {err}
    </div>
  );
}

function FieldLabelHelp({ param, label }: { param: ToolParam; label: string }) {
  return <CatalogHelp term={label} help={param.help} />;
}

/** A short "formula syntax" note next to expression fields. */
function FormulaHint() {
  const { t } = useTranslation('science');
  return (
    <span className="inline-flex items-center gap-1 text-[11px] text-ink-500 dark:text-ink-400">
      {t('form.formulaSyntax')}
      <HelpTip id="science.formula" />
    </span>
  );
}
