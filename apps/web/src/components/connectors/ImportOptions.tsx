import { useId } from 'react';
import { useTranslation } from 'react-i18next';
import type { ConnectorField, ConnectorSpec } from '@/api/connectorsApi';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { fieldHelpId, hasCapability, isCollectionSpec } from './connectors.helpers';

function OptionInput({
  id,
  field,
  value,
  onChange,
  placeholder,
}: {
  id: string;
  field: ConnectorField;
  value: string;
  onChange: (v: string) => void;
  placeholder?: string;
}) {
  if (field.type === 'select') {
    return (
      <Select
        id={id}
        value={value}
        onChange={onChange}
        options={[{ value: '', label: '' }, ...(field.options ?? []).filter((o) => o !== '').map((o) => ({ value: o, label: o }))]}
      />
    );
  }
  if (field.type === 'bool') {
    return (
      <input
        id={id}
        type="checkbox"
        checked={value === 'true'}
        onChange={(e) => onChange(e.target.checked ? 'true' : '')}
      />
    );
  }
  if (field.type === 'textarea') {
    return (
      <textarea
        id={id}
        className="input w-full font-mono text-xs"
        rows={3}
        value={value}
        placeholder={field.placeholder}
        onChange={(e) => onChange(e.target.value)}
      />
    );
  }
  return (
    <input
      id={id}
      className="input w-full"
      type={field.type === 'number' ? 'number' : 'text'}
      value={value}
      placeholder={placeholder ?? field.placeholder}
      onChange={(e) => onChange(e.target.value)}
    />
  );
}

function Row({
  field,
  title,
  value,
  onChange,
  placeholder,
}: {
  field: ConnectorField;
  title: string;
  value: string;
  onChange: (v: string) => void;
  placeholder?: string;
}) {
  const id = useId();
  return (
    <div>
      <div className="flex items-center gap-1">
        <label className="field" htmlFor={id}>
          {title}
        </label>
        <HelpTip id={fieldHelpId(field.key)} />
      </div>
      <OptionInput id={id} field={field} value={value} onChange={onChange} placeholder={placeholder} />
    </div>
  );
}

const NUM: ConnectorField['type'] = 'number';

export interface ImportOptionsProps {
  spec: ConnectorSpec | undefined;
  values: Record<string, string>;
  onChange: (values: Record<string, string>) => void;
}

/** Per-import choices: the spec's own options, a row limit, and the incremental key where offered. */
export function ImportOptions({ spec, values, onChange }: ImportOptionsProps) {
  const { t } = useTranslation('connectors');
  const { t: th } = useTranslation('help');
  const title = (k: string) => (th as unknown as (key: string) => string)(`connectors.${k}.title`);
  if (!spec) return null;
  const set = (k: string) => (v: string) => onChange({ ...values, [k]: v });
  const incremental = hasCapability(spec, 'incremental');
  const own = spec.options.filter((o) => !['limit', 'sample_size'].includes(o.key));
  const common: ConnectorField[] = [{ key: 'limit', type: NUM }];
  if (isCollectionSpec(spec)) common.push({ key: 'sample_size', type: NUM });
  if (own.length === 0 && !incremental && !isCollectionSpec(spec)) return null;
  return (
    <fieldset className="space-y-3 rounded-lg border border-ink-200 p-3 dark:border-ink-700">
      <legend className="px-1 text-xs font-semibold">
        {t('options.title')} <HelpTip id="connectors.options" />
      </legend>
      {own.map((f) => (
        <Row key={f.key} field={f} title={title(f.key)} value={values[f.key] ?? ''} onChange={set(f.key)} />
      ))}
      {common.map((f) => (
        <Row
          key={f.key}
          field={f}
          title={t(f.key === 'limit' ? 'options.limit' : 'options.sampleSize')}
          placeholder={f.key === 'limit' ? t('options.limitPlaceholder') : undefined}
          value={values[f.key] ?? ''}
          onChange={set(f.key)}
        />
      ))}
      {incremental && (
        <div className="space-y-3">
          <p className="text-xs text-ink-500">
            <strong>{t('options.incrementalTitle')}</strong> {t('options.incrementalHint')}
          </p>
          <Row
            field={{ key: 'incremental_key', type: 'text' }}
            title={t('options.key')}
            placeholder={t('options.keyPlaceholder')}
            value={values.incremental_key ?? ''}
            onChange={set('incremental_key')}
          />
          {(values.incremental_key ?? '').trim() !== '' && (
            <>
              <Row
                field={{ key: 'incremental_unique_key', type: 'text' }}
                title={t('options.uniqueKey')}
                value={values.incremental_unique_key ?? ''}
                onChange={set('incremental_unique_key')}
              />
              <Row
                field={{ key: 'incremental_full', type: 'bool' }}
                title={t('options.full')}
                value={values.incremental_full ?? ''}
                onChange={set('incremental_full')}
              />
            </>
          )}
        </div>
      )}
    </fieldset>
  );
}
