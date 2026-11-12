/**
 * Shared connection fields (per-kind config + credential handling).
 *
 * Used by the Connections page "New connection" dialog and by the Data
 * step "Add data" dialog so both create connections the same way. The
 * password never lives in the connection config: it is stored as a
 * workspace Secret and the connection links to it by id.
 */
import { useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import { secretsApi } from '@/api/endpoints';
import { Select } from './ui/Select';
import {
  KIND_SCHEMAS,
  kindUsesSecret,
  readOnlyLoginHint,
  secretIsOptional,
  secretLabel,
} from './connectionForm.helpers';

/** Pill shown next to connector kinds that have not been proven against the
 *  real service. Renders nothing for stable kinds. */
export function MaturityBadge({ maturity }: { maturity?: string }) {
  if (maturity !== 'experimental') return null;
  return (
    <span
      className="pill-warn"
      title="Implemented but not yet verified against the real service"
    >
      Experimental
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
  const secrets = useQuery({
    queryKey: ['secrets', wsId],
    queryFn: () => secretsApi.list(wsId),
    enabled: !!wsId && kindUsesSecret(kind),
  });
  const secretOptions = useMemo(
    () => [
      {
        value: '',
        label: secretIsOptional(kind) ? 'None / add a new key' : 'Add a new password',
      },
      ...(secrets.data ?? []).map((s) => ({ value: s.id, label: s.name })),
    ],
    [secrets.data, kind],
  );
  const schema = KIND_SCHEMAS[kind] ?? [];
  const loginHint = readOnlyLoginHint(kind);

  return (
    <div className="space-y-3">
      {schema.map((f) => (
        <label key={f.key} className="block">
          <span className="field">{f.label}</span>
          <input
            className="input w-full"
            type={f.type ?? 'text'}
            placeholder={f.placeholder}
            value={values[f.key] ?? ''}
            onChange={(e) => onValuesChange({ ...values, [f.key]: e.target.value })}
          />
        </label>
      ))}
      {loginHint && (
        <p className="text-xs text-ink-500" data-testid="read-only-login-hint">
          {loginHint}
        </p>
      )}
      {kindUsesSecret(kind) && (
        <>
          <div>
            <span className="field">Credentials</span>
            <Select
              aria-label="Credentials"
              value={secretId}
              onChange={onSecretIdChange}
              options={secretOptions}
            />
          </div>
          {!secretId && (
            <div>
              <label className="field" htmlFor="connection-password">
                {secretLabel(kind)}
                {secretIsOptional(kind) ? ' (optional)' : ''}
              </label>
              {kind === 'bigquery' ? (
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
              <span className="mt-1 block text-xs text-ink-500">
                {secretIsOptional(kind)
                  ? "Leave empty to use the server's own Google credentials. "
                  : ''}
                Saved as an encrypted workspace secret; it is never shown again.
              </span>
            </div>
          )}
        </>
      )}
    </div>
  );
}
