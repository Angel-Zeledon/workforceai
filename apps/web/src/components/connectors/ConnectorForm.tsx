import { useId, useMemo, useRef } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { secretsApi } from '@/api/endpoints';
import type { ConnectorField, ConnectorSpec } from '@/api/connectorsApi';
import { AdvancedSection } from '@/components/ui/AdvancedSection';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { ConnectionFields } from '@/components/ConnectionForm';
import { fieldHelpId, fieldValue, secretHelpId } from './connectors.helpers';

/** Spec fields that are a database file chosen from disk, not typed text. */
export const FILE_FIELD = 'database_file';

const DB_FILE_ACCEPT: Record<string, string> = {
  sqlite: '.sqlite,.sqlite3,.db',
  duckdb: '.duckdb',
};

export interface ConnectorFormProps {
  wsId: string;
  spec: ConnectorSpec;
  values: Record<string, string>;
  onValuesChange: (values: Record<string, string>) => void;
  secretId: string;
  onSecretIdChange: (id: string) => void;
  newPassword: string;
  onNewPasswordChange: (value: string) => void;
  /** The chosen database file (sqlite / duckdb). */
  databaseFile?: File | null;
  onDatabaseFileChange?: (file: File | null) => void;
}

function useHelpTitle() {
  const { t } = useTranslation('help');
  const text = t as unknown as (key: string) => string;
  return (key: string) => text(`connectors.${key}.title`);
}

function SpecField({
  field,
  spec,
  values,
  onChange,
  databaseFile,
  onDatabaseFileChange,
}: {
  field: ConnectorField;
  spec: ConnectorSpec;
  values: Record<string, string>;
  onChange: (key: string, value: string) => void;
  databaseFile?: File | null;
  onDatabaseFileChange?: (f: File | null) => void;
}) {
  const { t } = useTranslation('connectors');
  const title = useHelpTitle();
  const id = useId();
  const fileRef = useRef<HTMLInputElement | null>(null);
  const label = title(field.key);
  const value = fieldValue(field, values);
  const required = field.required ? (
    <span aria-label={t('form.requiredMark')} className="text-danger-600">
      *
    </span>
  ) : null;
  const head = (
    <div className="flex items-center gap-1">
      <label className="field" htmlFor={id}>
        {label}
      </label>
      {required}
      <HelpTip id={fieldHelpId(field.key)} />
    </div>
  );

  let input;
  if (field.key === FILE_FIELD) {
    input = (
      <div className="flex items-center gap-2">
        <input
          ref={fileRef}
          id={id}
          type="file"
          accept={DB_FILE_ACCEPT[spec.kind]}
          className="block w-full text-sm"
          onChange={(e) => onDatabaseFileChange?.(e.target.files?.[0] ?? null)}
        />
        {databaseFile && <span className="text-xs text-ink-500">{databaseFile.name}</span>}
      </div>
    );
  } else if (field.type === 'select') {
    input = (
      <Select
        id={id}
        value={value}
        onChange={(v) => onChange(field.key, v)}
        options={[
          ...(field.required || field.default ? [] : [{ value: '', label: t('form.choose') }]),
          ...(field.options ?? []).filter((o) => o !== '').map((o) => ({ value: o, label: o })),
        ]}
      />
    );
  } else if (field.type === 'bool') {
    input = (
      <input
        id={id}
        type="checkbox"
        checked={value === 'true'}
        onChange={(e) => onChange(field.key, e.target.checked ? 'true' : '')}
      />
    );
  } else if (field.type === 'textarea') {
    input = (
      <textarea
        id={id}
        className="input w-full font-mono text-xs"
        rows={3}
        placeholder={field.placeholder}
        value={value}
        onChange={(e) => onChange(field.key, e.target.value)}
      />
    );
  } else {
    input = (
      <input
        id={id}
        className="input w-full"
        type={field.type === 'number' ? 'number' : 'text'}
        placeholder={field.placeholder}
        required={field.required}
        value={value}
        onChange={(e) => onChange(field.key, e.target.value)}
      />
    );
  }
  return (
    <div>
      {head}
      {input}
    </div>
  );
}

/** The connection form of any source: generated from its spec, or the hand-written one. */
export function ConnectorForm(props: ConnectorFormProps) {
  const { spec, wsId, values, onValuesChange, secretId, onSecretIdChange, newPassword, onNewPasswordChange } =
    props;
  const { t } = useTranslation('connectors');
  const title = useHelpTitle();
  const secrets = useQuery({
    queryKey: ['secrets', wsId],
    queryFn: () => secretsApi.list(wsId),
    enabled: !!wsId && !spec.legacy_form && spec.secret !== 'none',
  });
  const secretOptions = useMemo(
    () => [
      { value: '', label: t('form.secretNew') },
      ...(secrets.data ?? []).map((s) => ({ value: s.id, label: s.name })),
    ],
    [secrets.data, t],
  );
  const pwId = useId();

  if (spec.legacy_form) {
    return (
      <ConnectionFields
        wsId={wsId}
        kind={spec.kind}
        values={values}
        onValuesChange={onValuesChange}
        secretId={secretId}
        onSecretIdChange={onSecretIdChange}
        newPassword={newPassword}
        onNewPasswordChange={onNewPasswordChange}
      />
    );
  }

  const set = (key: string, v: string) => onValuesChange({ ...values, [key]: v });
  const basic = spec.fields.filter((f) => !f.advanced);
  const advanced = spec.fields.filter((f) => f.advanced);
  const render = (f: ConnectorField) => (
    <SpecField
      key={f.key}
      field={f}
      spec={spec}
      values={values}
      onChange={set}
      databaseFile={props.databaseFile}
      onDatabaseFileChange={props.onDatabaseFileChange}
    />
  );
  const secretLabel = title(`secret_${spec.secret}`);
  const multiline = spec.secret !== 'password' && spec.secret !== 'token';

  return (
    <div className="space-y-3">
      {spec.note && <p className="text-xs text-ink-500">{spec.note}</p>}
      {basic.map(render)}
      {advanced.length > 0 && (
        <AdvancedSection
          formId={`connector-${spec.kind}`}
          title={t('form.advanced')}
          hint={t('form.advancedHint')}
        >
          <div className="space-y-3">{advanced.map(render)}</div>
        </AdvancedSection>
      )}
      {spec.secret === 'none' ? (
        <p className="text-xs text-ink-500">{t('form.secretNone')}</p>
      ) : (
        <>
          <div>
            <div className="flex items-center gap-1">
              <span className="field">{t('form.secretPicker')}</span>
              <HelpTip id="connectors.saved_secret" />
            </div>
            <Select
              aria-label={t('form.secretPicker')}
              value={secretId}
              onChange={onSecretIdChange}
              options={secretOptions}
            />
          </div>
          {!secretId && (
            <div>
              <div className="flex items-center gap-1">
                <label className="field" htmlFor={pwId}>
                  {spec.secret_optional ? t('form.secretOptional', { label: secretLabel }) : secretLabel}
                </label>
                <HelpTip id={secretHelpId(spec.secret)} />
              </div>
              {multiline ? (
                <textarea
                  id={pwId}
                  className="input w-full font-mono text-xs"
                  rows={4}
                  value={newPassword}
                  onChange={(e) => onNewPasswordChange(e.target.value)}
                />
              ) : (
                <input
                  id={pwId}
                  className="input w-full"
                  type="password"
                  autoComplete="new-password"
                  value={newPassword}
                  onChange={(e) => onNewPasswordChange(e.target.value)}
                />
              )}
              <span className="mt-1 block text-xs text-ink-500">{t('form.savedAsSecret')}</span>
            </div>
          )}
        </>
      )}
    </div>
  );
}
