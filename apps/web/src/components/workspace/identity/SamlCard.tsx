import { useEffect, useId, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { FileUp, ShieldCheck } from 'lucide-react';
import { samlApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import type { SamlConfig, SamlConfigWrite, SsoRole } from '@/api/types';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Switch } from '@/components/ui/Switch';
import { HelpTip } from '@/components/ui/HelpTip';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { formatDate } from '@/i18n/format';
import { parseDomains } from '@/pages/workspaceSecurityDomains';
import { splitPems } from './saml.helpers';
import { CopyField } from './CopyField';

const ROLES: SsoRole[] = ['viewer', 'member', 'data_scientist', 'ml_engineer'];

interface Draft {
  enabled: boolean;
  entityId: string;
  ssoUrl: string;
  sloUrl: string;
  signRequests: boolean;
  certs: string;
  domains: string;
  role: SsoRole;
  enforce: boolean;
  idpInitiated: boolean;
  emailAttr: string;
  nameAttr: string;
  groupsAttr: string;
}

function draftOf(c: SamlConfig | null): Draft {
  return {
    enabled: c ? c.enabled : true,
    entityId: c?.idp_entity_id ?? '',
    ssoUrl: c?.idp_sso_url ?? '',
    sloUrl: c?.idp_slo_url ?? '',
    signRequests: c?.sign_requests ?? true,
    certs: '',
    domains: (c?.allowed_domains ?? []).join(', '),
    role: c && ROLES.includes(c.default_role as SsoRole) ? (c.default_role as SsoRole) : 'member',
    enforce: c?.enforce_sso ?? false,
    idpInitiated: c?.allow_idp_initiated ?? false,
    emailAttr: c?.email_attribute ?? '',
    nameAttr: c?.name_attribute ?? '',
    groupsAttr: c?.groups_attribute ?? '',
  };
}

/** SAML 2.0 single sign-on: identity-provider settings, the values to give it, enable / remove. */
export function SamlCard({ wsId }: { wsId: string }) {
  const { t } = useTranslation('settings');
  const qc = useQueryClient();
  const id = useId();
  const cfg = useQuery({ queryKey: ['saml', wsId], queryFn: () => samlApi.get(wsId) });
  const sp = useQuery({ queryKey: ['saml-sp', wsId], queryFn: () => samlApi.serviceProvider(wsId) });
  const [d, setD] = useState<Draft>(() => draftOf(null));
  const [metaXml, setMetaXml] = useState('');
  const [metaUrl, setMetaUrl] = useState('');
  const [note, setNote] = useState<string | null>(null);
  const [confirmRemove, setConfirmRemove] = useState(false);
  useEffect(() => {
    if (cfg.data !== undefined) setD(draftOf(cfg.data));
  }, [cfg.data]);
  const set = <K extends keyof Draft>(k: K, v: Draft[K]) => setD((prev) => ({ ...prev, [k]: v }));

  const importMeta = useMutation({
    mutationFn: () =>
      samlApi.parseMetadata(wsId, metaXml.trim() ? { xml: metaXml.trim() } : { url: metaUrl.trim() }),
    onSuccess: (r) => {
      setD((prev) => ({
        ...prev,
        entityId: r.idp_entity_id,
        ssoUrl: r.idp_sso_url,
        sloUrl: r.idp_slo_url ?? '',
        certs: r.idp_certs.join('\n\n'),
      }));
      setNote(t('identity.saml.imported', { count: r.idp_certs.length }));
    },
  });

  const save = useMutation({
    mutationFn: () => {
      const certs = splitPems(d.certs);
      const body: SamlConfigWrite = {
        enabled: d.enabled,
        idp_entity_id: d.entityId.trim(),
        idp_sso_url: d.ssoUrl.trim(),
        idp_slo_url: d.sloUrl.trim() || null,
        sign_requests: d.signRequests,
        allowed_domains: parseDomains(d.domains),
        default_role: d.role,
        enforce_sso: d.enforce && d.enabled,
        allow_idp_initiated: d.idpInitiated,
        email_attribute: d.emailAttr.trim() || null,
        name_attribute: d.nameAttr.trim() || null,
        groups_attribute: d.groupsAttr.trim() || null,
      };
      if (certs.length) body.idp_certs = certs;
      return samlApi.save(wsId, body);
    },
    onSuccess: (data) => {
      qc.setQueryData(['saml', wsId], data);
      setNote(t('identity.saml.saved'));
    },
  });
  const remove = useMutation({
    mutationFn: () => samlApi.remove(wsId),
    onSuccess: () => {
      setConfirmRemove(false);
      setNote(null);
      qc.setQueryData(['saml', wsId], null);
    },
  });

  const c = cfg.data ?? null;
  const spValues = c ?? sp.data ?? null;
  const hasCerts = splitPems(d.certs).length > 0 || (c?.idp_certs.length ?? 0) > 0;
  const sloOk = !d.sloUrl.trim() || /^https:\/\//i.test(d.sloUrl.trim());
  const canSave =
    !!d.entityId.trim() &&
    /^https?:\/\//i.test(d.ssoUrl.trim()) &&
    sloOk &&
    parseDomains(d.domains).length > 0 &&
    hasCerts;

  return (
    <Card
      header={
        <>
          <ShieldCheck className="h-4 w-4 text-ink-500" aria-hidden />
          <span>{t('identity.saml.title')}</span>
          <HelpTip id="workspace.saml" />
          {c && (
            <span className={`ml-auto text-xs font-normal ${c.enabled ? 'text-success-700 dark:text-success-400' : 'text-ink-500'}`}>
              {c.enabled ? t('identity.saml.statusOn') : t('identity.saml.statusOff')}
            </span>
          )}
        </>
      }
    >
      <p className="mb-4 text-sm text-ink-500 dark:text-ink-400">{t('identity.saml.intro')}</p>
      {cfg.isLoading && <p className="hint">{t('states.loading', { ns: 'common' })}</p>}
      {cfg.error && (
        <p role="alert" className="error mb-3">
          {errorMessage(cfg.error)}
        </p>
      )}
      {!cfg.isLoading && !cfg.error && (
        <div className="space-y-6">
          <section aria-labelledby={`${id}-sp`} className="space-y-3">
            <h3 id={`${id}-sp`} className="inline-flex items-center gap-1 text-sm font-medium text-ink-900 dark:text-ink-50">
              {t('identity.saml.spTitle')}
              <HelpTip id="workspace.samlSpValues" />
            </h3>
            {spValues ? (
              <div className="grid gap-3 md:grid-cols-2">
                <CopyField label={t('identity.saml.spEntityId')} value={spValues.sp_entity_id} />
                <CopyField label={t('identity.saml.acsUrl')} value={spValues.acs_url} />
                <CopyField label={t('identity.saml.metadataUrl')} value={spValues.metadata_url} />
                <CopyField label={t('identity.saml.loginUrl')} value={spValues.login_url} />
                {spValues.slo_url && <CopyField label={t('identity.saml.sloUrl')} value={spValues.slo_url} />}
              </div>
            ) : sp.isLoading ? null : (
              <p className="hint">{t('identity.saml.spUnavailable')}</p>
            )}
          </section>

          <section aria-labelledby={`${id}-meta`} className="space-y-3 border-t border-[#f1f1f3] pt-4 dark:border-ink-800">
            <h3 id={`${id}-meta`} className="text-sm font-medium text-ink-900 dark:text-ink-50">
              {t('identity.saml.importTitle')}
            </h3>
            <p className="hint">{t('identity.saml.importHint')}</p>
            <div className="grid gap-3 md:grid-cols-2">
              <div>
                <label className="field" htmlFor={`${id}-mxml`}>
                  {t('identity.saml.metadataXml')}
                </label>
                <textarea
                  id={`${id}-mxml`}
                  className="input h-24 font-mono text-xs"
                  spellCheck={false}
                  value={metaXml}
                  onChange={(e) => setMetaXml(e.target.value)}
                />
              </div>
              <div>
                <label className="field" htmlFor={`${id}-murl`}>
                  {t('identity.saml.metadataUrlInput')}
                </label>
                <input
                  id={`${id}-murl`}
                  className="input"
                  type="url"
                  inputMode="url"
                  placeholder="https://"
                  disabled={!!metaXml.trim()}
                  value={metaUrl}
                  onChange={(e) => setMetaUrl(e.target.value)}
                />
              </div>
            </div>
            <Button
              icon={FileUp}
              disabled={(!metaXml.trim() && !metaUrl.trim()) || importMeta.isPending}
              onClick={() => {
                setNote(null);
                importMeta.mutate();
              }}
            >
              {importMeta.isPending ? t('identity.saml.importing') : t('identity.saml.import')}
            </Button>
            {importMeta.error && (
              <p role="alert" className="error">
                {errorMessage(importMeta.error)}
              </p>
            )}
          </section>

          <form
            className="grid gap-4 border-t border-[#f1f1f3] pt-4 md:grid-cols-2 dark:border-ink-800"
            onSubmit={(e) => {
              e.preventDefault();
              setNote(null);
              if (canSave) save.mutate();
            }}
          >
            <div>
              <label className="field" htmlFor={`${id}-eid`}>
                {t('identity.saml.idpEntityId')}
              </label>
              <input id={`${id}-eid`} className="input" value={d.entityId} onChange={(e) => set('entityId', e.target.value)} />
            </div>
            <div>
              <label className="field" htmlFor={`${id}-url`}>
                {t('identity.saml.idpSsoUrl')}
              </label>
              <input
                id={`${id}-url`}
                className="input"
                type="url"
                inputMode="url"
                value={d.ssoUrl}
                onChange={(e) => set('ssoUrl', e.target.value)}
              />
            </div>
            <div className="md:col-span-2">
              <div className="mb-1 flex items-center gap-1">
                <label className="field" htmlFor={`${id}-slo`}>
                  {t('identity.saml.idpSloUrl')}
                </label>
                <HelpTip id="workspace.samlSlo" />
              </div>
              <input
                id={`${id}-slo`}
                className="input"
                type="url"
                inputMode="url"
                placeholder="https://"
                aria-invalid={!sloOk || undefined}
                value={d.sloUrl}
                onChange={(e) => set('sloUrl', e.target.value)}
              />
              <p className={`mt-1 ${sloOk ? 'hint' : 'error'}`}>
                {sloOk ? t('identity.saml.idpSloHint') : t('identity.saml.idpSloHttps')}
              </p>
            </div>
            <div className="md:col-span-2">
              <label className="field" htmlFor={`${id}-certs`}>
                {t('identity.saml.certs')}
              </label>
              {c && c.idp_certs.length > 0 && (
                <ul className="mb-2 space-y-1 text-xs text-ink-600 dark:text-ink-300" aria-label={t('identity.saml.currentCerts')}>
                  {c.idp_certs.map((cert) => (
                    <li key={cert.fingerprint_sha256}>
                      <span data-i18n-ignore className="font-mono">
                        {cert.subject || cert.fingerprint_sha256.slice(0, 23)}
                      </span>{' '}
                      {cert.not_after && t('identity.saml.expires', { date: formatDate(cert.not_after, 'date') })}
                    </li>
                  ))}
                </ul>
              )}
              <textarea
                id={`${id}-certs`}
                className="input h-28 font-mono text-xs"
                spellCheck={false}
                placeholder="-----BEGIN CERTIFICATE-----"
                value={d.certs}
                onChange={(e) => set('certs', e.target.value)}
              />
              <p className="hint mt-1">{c ? t('identity.saml.certsKeep') : t('identity.saml.certsHint')}</p>
            </div>
            <div>
              <label className="field" htmlFor={`${id}-domains`}>
                {t('security.sso.domains')}
              </label>
              <input
                id={`${id}-domains`}
                className="input"
                placeholder={t('security.sso.domainsPlaceholder')}
                value={d.domains}
                onChange={(e) => set('domains', e.target.value)}
              />
              <p className="hint mt-1">{t('identity.saml.domainsHint')}</p>
            </div>
            <div>
              <label className="field" htmlFor={`${id}-role`}>
                {t('security.sso.defaultRole')}
              </label>
              <select id={`${id}-role`} className="input" value={d.role} onChange={(e) => set('role', e.target.value as SsoRole)}>
                {ROLES.map((r) => (
                  <option key={r} value={r}>
                    {t(`security.sso.roles.${r}`)}
                  </option>
                ))}
              </select>
            </div>
            <div className="flex items-center gap-3">
              <Switch checked={d.enabled} onChange={(v) => set('enabled', v)} aria-label={t('identity.saml.enabled')} />
              <span className="text-sm">{t('identity.saml.enabled')}</span>
            </div>
            <div>
              <div className="flex items-center gap-3">
                <Switch
                  checked={d.enforce && d.enabled}
                  disabled={!d.enabled}
                  onChange={(v) => set('enforce', v)}
                  aria-label={t('security.sso.enforce')}
                />
                <span className="inline-flex items-center gap-1 text-sm">
                  {t('security.sso.enforce')}
                  <HelpTip id="workspace.ssoEnforce" />
                </span>
              </div>
              <p className="hint mt-1">{t('security.sso.enforceHint')}</p>
            </div>
            <div className="md:col-span-2">
              <div className="flex items-center gap-3">
                <Switch
                  checked={d.idpInitiated}
                  onChange={(v) => set('idpInitiated', v)}
                  aria-label={t('identity.saml.idpInitiated')}
                />
                <span className="inline-flex items-center gap-1 text-sm">
                  {t('identity.saml.idpInitiated')}
                  <HelpTip id="workspace.samlIdpInitiated" />
                </span>
              </div>
            </div>
            <div className="md:col-span-2">
              <div className="flex items-center gap-3">
                <Switch
                  checked={d.signRequests}
                  onChange={(v) => set('signRequests', v)}
                  aria-label={t('identity.saml.signRequests')}
                />
                <span className="inline-flex items-center gap-1 text-sm">
                  {t('identity.saml.signRequests')}
                  <HelpTip id="workspace.samlSignRequests" />
                </span>
              </div>
            </div>
            <details className="md:col-span-2">
              <summary className="cursor-pointer text-sm font-medium text-ink-700 dark:text-ink-200">
                {t('identity.saml.attributes')}
              </summary>
              <p className="hint mt-2">{t('identity.saml.attributesHint')}</p>
              <div className="mt-3 grid gap-3 md:grid-cols-3">
                {(
                  [
                    ['emailAttr', 'identity.saml.emailAttr'],
                    ['nameAttr', 'identity.saml.nameAttr'],
                    ['groupsAttr', 'identity.saml.groupsAttr'],
                  ] as const
                ).map(([key, label]) => (
                  <div key={key}>
                    <label className="field" htmlFor={`${id}-${key}`}>
                      {t(label)}
                    </label>
                    <input
                      id={`${id}-${key}`}
                      className="input font-mono text-xs"
                      placeholder={t('identity.saml.attrDefault')}
                      value={d[key]}
                      onChange={(e) => set(key, e.target.value)}
                    />
                  </div>
                ))}
              </div>
            </details>
            <div className="flex flex-wrap items-center gap-2 md:col-span-2">
              <Button type="submit" variant="primary" disabled={!canSave || save.isPending}>
                {save.isPending ? t('states.saving', { ns: 'common' }) : t('actions.save', { ns: 'common' })}
              </Button>
              {c && (
                <Button className="!text-red-600 dark:!text-red-400" onClick={() => setConfirmRemove(true)}>
                  {t('identity.saml.remove')}
                </Button>
              )}
              {note && (
                <span role="status" className="text-sm text-ink-600 dark:text-ink-300">
                  {note}
                </span>
              )}
            </div>
            {save.error && (
              <p role="alert" className="error md:col-span-2">
                {errorMessage(save.error)}
              </p>
            )}
          </form>
        </div>
      )}
      <ConfirmDialog
        open={confirmRemove}
        title={t('identity.saml.removeTitle')}
        body={t('identity.saml.removeBody')}
        confirmLabel={t('identity.saml.remove')}
        pending={remove.isPending}
        error={remove.error ? errorMessage(remove.error) : undefined}
        onConfirm={() => remove.mutate()}
        onClose={() => setConfirmRemove(false)}
      />
    </Card>
  );
}
