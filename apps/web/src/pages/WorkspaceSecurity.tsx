/**
 * Settings > Security: single sign-on (OIDC), audit export with
 * retention, and the API keys limited to this workspace. The API enforces the
 * roles and the plan; refusals come back as coded errors shown inline.
 */
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useEffect, useId, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { Copy, Download, KeyRound, ShieldCheck } from 'lucide-react';
import { auditExportApi, ssoApi, workspaceKeysApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { saveBlob } from '@/api/downloads';
import type { AuditExportFormat, SsoConfig, SsoRole, WorkspaceApiKeyRead } from '@/api/types';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Switch } from '@/components/ui/Switch';
import { SectionHeader } from '@/components/ui/SectionHeader';
import { HelpTip } from '@/components/ui/HelpTip';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { RowSecurityCard } from '@/components/workspace/RowSecurityCard';
import { MyRowSecurityCard } from '@/components/restgaps/MyRowSecurityCard';
import { EmbedTokensCard } from '@/components/workspace/EmbedTokensCard';
import { formatDate } from '@/i18n/format';
import { parseDomains } from './workspaceSecurityDomains';

const ROLES: SsoRole[] = ['viewer', 'member', 'data_scientist', 'ml_engineer'];

function SsoCard({ wsId }: { wsId: string }) {
  const { t } = useTranslation('settings');
  const qc = useQueryClient();
  const id = useId();
  const cfg = useQuery({ queryKey: ['sso', wsId], queryFn: () => ssoApi.get(wsId) });
  const [issuer, setIssuer] = useState('');
  const [clientId, setClientId] = useState('');
  const [secret, setSecret] = useState('');
  const [domains, setDomains] = useState('');
  const [role, setRole] = useState<SsoRole>('member');
  const [enabled, setEnabled] = useState(true);
  const [enforce, setEnforce] = useState(false);
  const [confirmRemove, setConfirmRemove] = useState(false);
  const [note, setNote] = useState<string | null>(null);

  useEffect(() => {
    const c: SsoConfig | undefined = cfg.data;
    if (!c) return;
    setIssuer(c.issuer ?? '');
    setClientId(c.client_id ?? '');
    setSecret('');
    setDomains((c.allowed_domains ?? []).join(', '));
    setRole(ROLES.includes(c.default_role as SsoRole) ? (c.default_role as SsoRole) : 'member');
    setEnabled(c.configured ? c.enabled : true);
    setEnforce(c.enforce_sso);
  }, [cfg.data]);

  const save = useMutation({
    mutationFn: () =>
      ssoApi.save(wsId, {
        issuer: issuer.trim(),
        client_id: clientId.trim(),
        client_secret: secret || undefined,
        allowed_domains: parseDomains(domains),
        default_role: role,
        enabled,
        enforce_sso: enforce && enabled,
      }),
    onSuccess: (data) => {
      qc.setQueryData(['sso', wsId], data);
      setNote(t('security.sso.saved'));
    },
  });
  const test = useMutation({
    mutationFn: () => ssoApi.test(wsId),
    onSuccess: (r) => setNote(r.ok ? t('security.sso.testOk') : t('security.sso.testFailed')),
  });
  const remove = useMutation({
    mutationFn: () => ssoApi.remove(wsId),
    onSuccess: () => {
      setConfirmRemove(false);
      setNote(null);
      void qc.invalidateQueries({ queryKey: ['sso', wsId] });
    },
  });

  const c = cfg.data;
  const canSave =
    !!issuer.trim() &&
    !!clientId.trim() &&
    parseDomains(domains).length > 0 &&
    (!!secret || !!c?.client_secret_set);

  return (
    <Card
      header={
        <>
          <ShieldCheck className="h-4 w-4 text-ink-500" aria-hidden />
          <span>{t('security.sso.title')}</span>
        </>
      }
    >
      <p className="mb-4 text-sm text-ink-500 dark:text-ink-400">{t('security.sso.intro')}</p>
      {cfg.error && <p role="alert" className="error mb-3">{errorMessage(cfg.error)}</p>}
      {c && !c.available && <p className="hint mb-3">{t('security.sso.notAvailable')}</p>}
      {c?.redirect_uri && (
        <div className="mb-4">
          <div className="mb-1.5 flex items-center gap-1">
            <span className="field !mb-0">{t('security.sso.redirect')}</span>
          </div>
          <div className="flex items-center gap-2">
            <code className="min-w-0 flex-1 truncate rounded-md bg-ink-100 px-2 py-1.5 text-xs dark:bg-ink-800">
              {c.redirect_uri}
            </code>
            <Button
              icon={Copy}
              aria-label={t('security.sso.copy')}
              onClick={() => void navigator.clipboard?.writeText(c.redirect_uri ?? '')}
            />
          </div>
          <p className="hint mt-1">{t('security.sso.redirectHint')}</p>
        </div>
      )}
      <form
        className="grid gap-4 md:grid-cols-2"
        onSubmit={(e) => {
          e.preventDefault();
          setNote(null);
          save.mutate();
        }}
      >
        <div className="md:col-span-2">
          <HelpLabel htmlFor={`${id}-issuer`} help="workspace.ssoIssuer">
            {t('security.sso.issuer')}
          </HelpLabel>
          <input
            id={`${id}-issuer`}
            className="input"
            type="url"
            inputMode="url"
            value={issuer}
            onChange={(e) => setIssuer(e.target.value)}
          />
        </div>
        <div>
          <HelpLabel htmlFor={`${id}-cid`} help="workspace.ssoClientId">
            {t('security.sso.clientId')}
          </HelpLabel>
          <input
            id={`${id}-cid`}
            className="input"
            autoComplete="off"
            value={clientId}
            onChange={(e) => setClientId(e.target.value)}
          />
        </div>
        <div>
          <HelpLabel htmlFor={`${id}-secret`} help="workspace.ssoClientSecret">
            {t('security.sso.clientSecret')}
          </HelpLabel>
          <input
            id={`${id}-secret`}
            className="input"
            type="password"
            autoComplete="new-password"
            value={secret}
            onChange={(e) => setSecret(e.target.value)}
          />
          {c?.client_secret_set && <p className="hint mt-1">{t('security.sso.secretKept')}</p>}
        </div>
        <div>
          <HelpLabel htmlFor={`${id}-domains`} help="workspace.ssoDomains">
            {t('security.sso.domains')}
          </HelpLabel>
          <input
            id={`${id}-domains`}
            className="input"
            placeholder={t('security.sso.domainsPlaceholder')}
            value={domains}
            onChange={(e) => setDomains(e.target.value)}
          />
          <p className="hint mt-1">{t('security.sso.domainsHint')}</p>
        </div>
        <div>
          <HelpLabel htmlFor={`${id}-role`} help="workspace.ssoDefaultRole">
            {t('security.sso.defaultRole')}
          </HelpLabel>
          <select
            id={`${id}-role`}
            className="input"
            value={role}
            onChange={(e) => setRole(e.target.value as SsoRole)}
          >
            {ROLES.map((r) => (
              <option key={r} value={r}>
                {t(`security.sso.roles.${r}`)}
              </option>
            ))}
          </select>
        </div>
        <div className="flex items-center gap-3">
          <Switch checked={enabled} onChange={setEnabled} aria-label={t('security.sso.enabled')} />
          <span className="text-sm">{t('security.sso.enabled')}</span>
        </div>
        <div>
          <div className="flex items-center gap-3">
            <Switch
              checked={enforce && enabled}
              onChange={setEnforce}
              disabled={!enabled}
              aria-label={t('security.sso.enforce')}
            />
            <span className="inline-flex items-center gap-1 text-sm">
              {t('security.sso.enforce')}
              <HelpTip id="workspace.ssoEnforce" />
              <HelpTip id="workspace.breakGlass" />
            </span>
          </div>
          <p className="hint mt-1">{t('security.sso.enforceHint')}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2 md:col-span-2">
          <Button type="submit" variant="primary" disabled={!canSave || save.isPending}>
            {save.isPending ? t('security.sso.saving') : t('security.sso.save')}
          </Button>
          {c?.configured && (
            <>
              <Button disabled={test.isPending} onClick={() => test.mutate()}>
                {test.isPending ? t('security.sso.testing') : t('security.sso.test')}
              </Button>
              <Button className="!text-red-600 dark:!text-red-400" onClick={() => setConfirmRemove(true)}>
                {t('security.sso.remove')}
              </Button>
            </>
          )}
          {note && <span role="status" className="text-sm text-ink-600 dark:text-ink-300">{note}</span>}
        </div>
        {(save.error || test.error) && (
          <p role="alert" className="error md:col-span-2">
            {errorMessage(save.error ?? test.error)}
          </p>
        )}
      </form>
      <ConfirmDialog
        open={confirmRemove}
        title={t('security.sso.removeTitle')}
        body={t('security.sso.removeBody')}
        confirmLabel={t('security.sso.removeConfirm')}
        pending={remove.isPending}
        error={remove.error ? errorMessage(remove.error) : undefined}
        onConfirm={() => remove.mutate()}
        onClose={() => setConfirmRemove(false)}
      />
    </Card>
  );
}

function AuditCard({ wsId }: { wsId: string }) {
  const { t } = useTranslation('settings');
  const qc = useQueryClient();
  const id = useId();
  const [format, setFormat] = useState<AuditExportFormat>('csv');
  const [since, setSince] = useState('');
  const [until, setUntil] = useState('');
  const [action, setAction] = useState('');
  const [days, setDays] = useState('');
  const [note, setNote] = useState<string | null>(null);
  const retention = useQuery({
    queryKey: ['audit-retention', wsId],
    queryFn: () => auditExportApi.getRetention(wsId),
  });
  useEffect(() => {
    if (retention.data) setDays(retention.data.days ? String(retention.data.days) : '');
  }, [retention.data]);

  const exportLog = useMutation({
    mutationFn: () =>
      auditExportApi.download(wsId, {
        format,
        action: action.trim() || undefined,
        since: since ? new Date(`${since}T00:00:00`).toISOString() : undefined,
        until: until ? new Date(`${until}T23:59:59`).toISOString() : undefined,
      }),
    onSuccess: ({ blob, rows, truncated }) => {
      saveBlob(blob, `audit-log.${format}`);
      setNote(t(truncated ? 'security.audit.truncated' : 'security.audit.done', { rows }));
    },
  });
  const saveRetention = useMutation({
    mutationFn: () => auditExportApi.setRetention(wsId, days.trim() ? Number(days) : null),
    onSuccess: (r) => {
      qc.setQueryData(['audit-retention', wsId], r);
      setNote(t('security.audit.retentionSaved'));
    },
  });
  const daysNumber = Number(days);
  const daysOk = !days.trim() || (Number.isInteger(daysNumber) && daysNumber >= 30 && daysNumber <= 3650);

  return (
    <Card
      header={
        <>
          <Download className="h-4 w-4 text-ink-500" aria-hidden />
          <span>{t('security.audit.title')}</span>
          <HelpTip id="workspace.auditExport" />
        </>
      }
    >
      <p className="mb-4 text-sm text-ink-500 dark:text-ink-400">{t('security.audit.intro')}</p>
      <form
        className="grid gap-4 sm:grid-cols-2 md:grid-cols-4"
        onSubmit={(e) => {
          e.preventDefault();
          setNote(null);
          exportLog.mutate();
        }}
      >
        <div>
          <HelpLabel htmlFor={`${id}-fmt`} help="workspace.auditExportFormat">{t('security.audit.format')}</HelpLabel>
          <select id={`${id}-fmt`} className="input" value={format} onChange={(e) => setFormat(e.target.value as AuditExportFormat)}>
            <option value="csv">{t('security.audit.csv')}</option>
            <option value="jsonl">{t('security.audit.jsonl')}</option>
          </select>
        </div>
        <div>
          <HelpLabel htmlFor={`${id}-from`} help="workspace.auditExportFrom">{t('security.audit.from')}</HelpLabel>
          <input id={`${id}-from`} className="input" type="date" value={since} onChange={(e) => setSince(e.target.value)} />
        </div>
        <div>
          <HelpLabel htmlFor={`${id}-to`} help="workspace.auditExportTo">{t('security.audit.to')}</HelpLabel>
          <input id={`${id}-to`} className="input" type="date" value={until} onChange={(e) => setUntil(e.target.value)} />
        </div>
        <div>
          <HelpLabel htmlFor={`${id}-action`} help="workspace.auditExportAction">{t('security.audit.action')}</HelpLabel>
          <input
            id={`${id}-action`}
            className="input"
            placeholder={t('security.audit.actionPlaceholder')}
            value={action}
            onChange={(e) => setAction(e.target.value)}
          />
        </div>
        <div className="sm:col-span-2 md:col-span-4">
          <Button type="submit" variant="primary" icon={Download} disabled={exportLog.isPending}>
            {exportLog.isPending ? t('security.audit.exporting') : t('security.audit.export')}
          </Button>
        </div>
      </form>
      {exportLog.error && <p role="alert" className="error mt-3">{errorMessage(exportLog.error)}</p>}

      <form
        className="mt-6 flex flex-wrap items-end gap-3 border-t border-[#f1f1f3] pt-4 dark:border-ink-800"
        onSubmit={(e) => {
          e.preventDefault();
          setNote(null);
          saveRetention.mutate();
        }}
      >
        <div className="w-56">
          <HelpLabel htmlFor={`${id}-days`} help="workspace.auditRetention">
            {t('security.audit.retention')}
          </HelpLabel>
          <input
            id={`${id}-days`}
            className="input"
            inputMode="numeric"
            placeholder={t('security.audit.retentionPlaceholder')}
            value={days}
            onChange={(e) => setDays(e.target.value)}
          />
        </div>
        <Button type="submit" disabled={!daysOk || saveRetention.isPending}>
          {t('security.audit.saveRetention')}
        </Button>
        <p className="hint w-full">{t('security.audit.retentionHint')}</p>
      </form>
      {saveRetention.error && <p role="alert" className="error mt-2">{errorMessage(saveRetention.error)}</p>}
      {note && <p role="status" className="mt-3 text-sm text-ink-600 dark:text-ink-300">{note}</p>}
    </Card>
  );
}

function keyStatus(k: WorkspaceApiKeyRead): 'revoked' | 'expired' | 'active' {
  if (k.revoked_at) return 'revoked';
  if (k.expires_at && new Date(k.expires_at) < new Date()) return 'expired';
  return 'active';
}

function KeysCard({ wsId }: { wsId: string }) {
  const { t } = useTranslation('settings');
  const qc = useQueryClient();
  const keys = useQuery({ queryKey: ['workspace-keys', wsId], queryFn: () => workspaceKeysApi.list(wsId) });
  const [target, setTarget] = useState<WorkspaceApiKeyRead | null>(null);
  const revoke = useMutation({
    mutationFn: (k: WorkspaceApiKeyRead) => workspaceKeysApi.revoke(wsId, k.id),
    onSuccess: () => {
      setTarget(null);
      void qc.invalidateQueries({ queryKey: ['workspace-keys', wsId] });
    },
  });
  return (
    <Card
      header={
        <>
          <KeyRound className="h-4 w-4 text-ink-500" aria-hidden />
          <span>{t('security.keys.title')}</span>
          <HelpTip id="workspace.workspaceKey" />
        </>
      }
    >
      <p className="mb-3 text-sm text-ink-500 dark:text-ink-400">{t('security.keys.intro')}</p>
      {keys.error && <p role="alert" className="error">{errorMessage(keys.error)}</p>}
      {keys.data && keys.data.length === 0 && <p className="hint">{t('security.keys.empty')}</p>}
      {keys.data && keys.data.length > 0 && (
        <div className="overflow-x-auto table-scroll">
          <table className="w-full text-sm">
            <thead className="text-ink-500">
              <tr>
                <th className="py-2 pr-3 text-left font-medium">{t('security.keys.name')}</th>
                <th className="py-2 pr-3 text-left font-medium">{t('security.keys.owner')}</th>
                <th className="py-2 pr-3 text-left font-medium">{t('security.keys.lastUsed')}</th>
                <th className="py-2 pr-3 text-left font-medium">{t('security.keys.status')}</th>
                <th className="py-2" />
              </tr>
            </thead>
            <tbody>
              {keys.data.map((k) => {
                const status = keyStatus(k);
                return (
                  <tr key={k.id} className="border-t border-[#f1f1f3] dark:border-ink-800">
                    <td className="py-2 pr-3">
                      {k.name} <code className="text-xs text-ink-500">{k.prefix}</code>
                    </td>
                    <td className="py-2 pr-3">{k.owner_email ?? ''}</td>
                    <td className="py-2 pr-3">{k.last_used_at ? formatDate(k.last_used_at) : t('security.keys.never')}</td>
                    <td className="py-2 pr-3">{t(`security.keys.${status}`)}</td>
                    <td className="py-2 text-right">
                      {status === 'active' && (
                        <Button className="!text-red-600 dark:!text-red-400" onClick={() => setTarget(k)}>
                          {t('security.keys.revoke')}
                        </Button>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      <ConfirmDialog
        open={!!target}
        title={t('security.keys.revokeTitle')}
        body={t('security.keys.revokeBody')}
        confirmLabel={t('security.keys.revokeConfirm')}
        pending={revoke.isPending}
        error={revoke.error ? errorMessage(revoke.error) : undefined}
        onConfirm={() => target && revoke.mutate(target)}
        onClose={() => setTarget(null)}
      />
    </Card>
  );
}

export function WorkspaceSecurity() {
  const { wsId = '' } = useParams<{ wsId: string }>();
  const { t } = useTranslation('settings');
  return (
    <div className="space-y-6">
      <SectionHeader title={t('security.title')} description={t('security.subtitle')} />
      <SsoCard wsId={wsId} />
      <AuditCard wsId={wsId} />
      <KeysCard wsId={wsId} />
      <MyRowSecurityCard wsId={wsId} />
      <RowSecurityCard wsId={wsId} />
      <EmbedTokensCard wsId={wsId} />
    </div>
  );
}
