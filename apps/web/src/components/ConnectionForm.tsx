/**
 * Shared connection fields (per-kind config + credential handling).
 *
 * Used by the Connections page "New connection" dialog and by the Data
 * step "Add data" dialog so both create connections the same way. The
 * password never lives in the connection config: it is stored as a
 * workspace Secret and the connection links to it by id.
 */
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { WithHelp } from '@/components/ui/HelpTip';
import type { HelpId } from '@/components/ui/HelpTip';

import { secretsApi } from '@/api/endpoints';
import { Select } from './ui/Select';
import { AdvancedSection } from './ui/AdvancedSection';
import { ShopifyRedirectHint } from './ShopifyRedirectHint';
import {
  KIND_SCHEMAS,
  kindUsesSecret,
  readOnlyLoginHint,
  secretIsOptional,
  secretIsRequired,
  secretLabel,
  selectChoices,
  serviceAccountEmail,
  storeKeyHint,
} from './connectionForm.helpers';

/** Help entries (`help/connectors.json`) of the hand-written fields that had no "(?)" yet. */
const LEGACY_HELP: Record<string, HelpId> = Object.fromEntries(
  [
    'host', 'port', 'database', 'user', 'schema', 'service_name', 'account', 'project_id', 'dataset',
    'bucket', 'region', 'prefix', 'url', 'records_path', 'format', 'provider', 'endpoint_url',
    'allow_write', 'write_prefix', 'since', 'cluster_id', 'server_hostname', 'http_path', 'catalog',
    'account_id', 'base_url', 'workspace', 'shop', 'site_url', 'path', 'ssl_mode',
  ].map((k) => [k, `connectors.${k}` as HelpId]),
);

/** Pill shown next to connector kinds that have not been proven against the
 *  real service. Renders nothing for stable kinds. */
export function MaturityBadge({ maturity }: { maturity?: string }) {
  const { t } = useTranslation('settings');
  if (maturity === 'beta') {
    return (
      <span className="pill-warn" title={t('connectionForm.betaHint')}>
        {t('connectionForm.beta')}
      </span>
    );
  }
  if (maturity !== 'experimental') return null;
  return (
    <span
      className="pill-warn"
      title={t('connectionForm.experimentalHint')}
    >
      {t('connectionForm.experimental')}
    </span>
  );
}

export interface ConnectionFieldsProps {
  wsId: string;
  kind: string;
  values: Record<string, string>;
  onValuesChange: (values: Record<string, string>) => void;
  secretId: string;
  onSecretIdChange: (id: string) => void;
  /** Password to store as a new Secret when no existing secret is picked. */
  newPassword: string;
  onNewPasswordChange: (value: string) => void;
}

export function ConnectionFields({
  wsId,
  kind,
  values,
  onValuesChange,
  secretId,
  onSecretIdChange,
  newPassword,
  onNewPasswordChange,
}: ConnectionFieldsProps) {
  const { t } = useTranslation('settings');
  const secrets = useQuery({
    queryKey: ['secrets', wsId],
    queryFn: () => secretsApi.list(wsId),
    enabled: !!wsId && kindUsesSecret(kind, values),
  });
  const secretOptions = useMemo(
    () => [
      {
        value: '',
        label: secretIsOptional(kind)
          ? t('connectionForm.secretNoneOrNewKey')
          : t('connectionForm.secretNewPassword'),
      },
      ...(secrets.data ?? []).map((s) => ({ value: s.id, label: s.name })),
    ],
    [secrets.data, kind, t],
  );
  const schema = KIND_SCHEMAS[kind] ?? [];
  const loginHint = readOnlyLoginHint(kind);
  const keyHint = storeKeyHint(kind, values);
  const usesSecret = kindUsesSecret(kind, values);
  const sheets = kind === 'google_sheets';
  const saEmail =
    sheets && values.auth === 'service_account' ? serviceAccountEmail(newPassword) : undefined;

  return (
    <div className="space-y-3">
      {schema.map((f) =>
        f.type === 'select' ? (
          <div key={f.key}>
            <span className="field">
              <WithHelp id={selectChoices(f.key, kind).help}>
                {t(`connectionForm.fields.${f.label}`)}
              </WithHelp>
            </span>
            <Select
              aria-label={t(`connectionForm.fields.${f.label}`)}
              value={values[f.key] ?? ''}
              onChange={(v) => onValuesChange({ ...values, [f.key]: v })}
              options={selectChoices(f.key, kind).options.map((o) => ({
                value: o.value,
                label: t(o.label),
              }))}
            />
          </div>
        ) : (
          <div key={f.key}>
            <HelpLabel
              htmlFor={`conn-field-${f.key}`}
              help={(f.help ?? LEGACY_HELP[f.key] ?? 'data.connection') as HelpId}
            >
              {t(`connectionForm.fields.${f.label}`)}
            </HelpLabel>
            <input
              id={`conn-field-${f.key}`}
              className="input w-full"
              type={f.type ?? 'text'}
              placeholder={f.placeholder}
              value={values[f.key] ?? ''}
              onChange={(e) => onValuesChange({ ...values, [f.key]: e.target.value })}
            />
          </div>
        ),
      )}
      {kind === 'spark' && (
        <p className="text-xs text-ink-500" data-testid="spark-connect-hint">
          <WithHelp id="data.sparkConnect">{t('connectionForm.sparkLead')}</WithHelp>
        </p>
      )}
      {loginHint && (
        <p className="text-xs text-ink-500" data-testid="read-only-login-hint">
          {t(loginHint)}
        </p>
      )}
      {keyHint && (
        <p className="text-xs text-ink-500" data-testid="store-key-hint">
          {t(keyHint)}
        </p>
      )}
      {kind === 'shopify' && values.auth === 'oauth' && <ShopifyRedirectHint />}
      {usesSecret && (
        <>
          <AdvancedSection
            formId="connection"
            title={t('connectionForm.advancedTitle')}
            hint={t('connectionForm.advancedHint')}
          >
            <div>
              <span className="field">
                <WithHelp id="data.credentials">{t('connectionForm.credentialsLabel')}</WithHelp>
              </span>
              <Select
                aria-label={t('connectionForm.credentialsLabel')}
                value={secretId}
                onChange={onSecretIdChange}
                options={secretOptions}
              />
            </div>
          </AdvancedSection>
          {!secretId && (
            <div>
              <HelpLabel
                htmlFor="connection-password"
                help={sheets ? 'bidata.sheetsSecret' : keyHint ? 'data.storeKey' : 'data.credentials'}
              >
                {keyHint ? (
                  t(secretLabel(kind, values))
                ) : secretIsOptional(kind) ? (
                  t('connectionForm.secretOptional', { label: t(secretLabel(kind)) })
                ) : (
                  t(secretLabel(kind))
                )}
              </HelpLabel>
              {kind === 'bigquery' || values.auth === 'service_account' ? (
                <textarea
                  id="connection-password"
                  className="input w-full font-mono text-xs"
                  rows={4}
                  value={newPassword}
                  onChange={(e) => onNewPasswordChange(e.target.value)}
                  placeholder='{"type": "service_account", ...}'
                />
              ) : (
                <input
                  id="connection-password"
                  className="input w-full"
                  type="password"
                  autoComplete="new-password"
                  value={newPassword}
                  onChange={(e) => onNewPasswordChange(e.target.value)}
                />
              )}
              {sheets && values.auth === 'service_account' && newPassword.trim() && (
                <p className="mt-1 text-xs text-ink-600 dark:text-ink-300" data-testid="sheets-share-with">
                  {saEmail
                    ? t('connectionForm.sheetsShareWith', { email: saEmail })
                    : t('connectionForm.sheetsKeyNoEmail')}
                </p>
              )}
              {secretIsRequired(kind, values) && !newPassword.trim() && (
                <p className="mt-1 text-xs text-ink-500">{t('connectionForm.secretRequiredHint')}</p>
              )}
              <span className="mt-1 block text-xs text-ink-500">
                {secretIsOptional(kind) ? `${t('connectionForm.googleFallbackHint')} ` : ''}
                {t('connectionForm.savedAsSecretHint')}
              </span>
            </div>
          )}
        </>
      )}
    </div>
  );
}
