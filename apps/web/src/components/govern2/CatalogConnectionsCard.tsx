import { useState, type ReactNode } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { billingApi } from '@/api/endpoints';
import { govern2Api, type CatalogKind } from '@/api/govern2';
import { StatusChip } from '@/components/deploy/StatusChip';
import { Button } from '@/components/ui/Button';
import { Select } from '@/components/ui/Select';
import { Switch } from '@/components/ui/Switch';
import { SectionHeader } from '@/components/ui/SectionHeader';
import { formatDateTime, formatInteger } from '@/i18n/format';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { EMPTY_CATALOG_FORM, buildCatalogBody, catalogFormValid, type CatalogForm } from './govern2.helpers';
import { ErrorBanner } from '@/components/ui/ErrorBanner';
import { useConfirmAction } from '@/components/useConfirmAction';

/** Unity Catalog and Microsoft Purview connections: one-way publishing of models, aliases and lineage. */
export function CatalogConnectionsCard() {
  const { ask, dialog } = useConfirmAction();
  const { wsId = '' } = useParams<{ wsId: string }>();
  const { t } = useTranslation('models');
  const { isAdmin } = useWorkspaceAccess(wsId);
  const qc = useQueryClient();
  const key = ['catalog-connections', wsId];
  const conns = useQuery({ queryKey: key, queryFn: () => govern2Api.catalogs.list(wsId), retry: false });
  const billing = useQuery({ queryKey: ['billing', wsId], queryFn: () => billingApi.get(wsId), enabled: !!wsId });
  const cap = billing.data?.limits?.max_catalog_connections ?? null;
  const [form, setForm] = useState<CatalogForm>(EMPTY_CATALOG_FORM);
  const [msg, setMsg] = useState<Record<string, { ok: boolean; text: string }>>({});
  const set = <K extends keyof CatalogForm>(k: K, v: CatalogForm[K]) => setForm((f) => ({ ...f, [k]: v }));
  const refresh = () => qc.invalidateQueries({ queryKey: key });
  const say = (id: string, ok: boolean, text: string) => setMsg((m) => ({ ...m, [id]: { ok, text } }));

  const create = useMutation({
    mutationFn: () => govern2Api.catalogs.create(wsId, buildCatalogBody(form)),
    onSuccess: () => {
      setForm(EMPTY_CATALOG_FORM);
      void refresh();
    },
  });
  const patch = useMutation({
    mutationFn: (v: { id: string; enabled: boolean }) => govern2Api.catalogs.patch(v.id, { enabled: v.enabled }),
    onSuccess: refresh,
  });
  const remove = useMutation({ mutationFn: (id: string) => govern2Api.catalogs.remove(id), onSuccess: refresh });
  const test = useMutation({
    mutationFn: (id: string) => govern2Api.catalogs.test(id).then((r) => ({ id, r })),
    onSuccess: ({ id, r }) => say(id, r.ok, r.ok ? t('govern2.catalogs.testOk') : t('govern2.catalogs.testFail', { error: r.error ?? '' })),
  });
  const sync = useMutation({
    mutationFn: (id: string) => govern2Api.catalogs.sync(id).then((r) => ({ id, r })),
    onSuccess: ({ id, r }) => {
      say(id, r.status === 'ok', r.status === 'ok' ? t('govern2.catalogs.syncOk') : t('govern2.catalogs.syncFail', { error: r.error ?? '' }));
      void refresh();
    },
  });
  const err = create.error ?? patch.error ?? remove.error ?? test.error ?? sync.error ?? conns.error;
  const n = conns.data?.length ?? 0;
  const unity = form.kind === 'unity_catalog';
  const field = (id: string, label: string, el: ReactNode) => (
    <div>
      <label className="field" htmlFor={id}>{label}</label>
      {el}
    </div>
  );
  const text = (id: string, label: string, k: keyof CatalogForm) =>
    field(id, label, <input id={id} className="input" value={form[k]} onChange={(e) => set(k, e.target.value as never)} />);

  return (
    <>
      {dialog}
    <section aria-labelledby="g2-catalogs" className="space-y-3">
      <SectionHeader
        id="g2-catalogs"
        title={t('govern2.catalogs.title')}
        description={t('govern2.catalogs.subtitle')}
        action={cap != null ? <span className="text-xs text-ink-500">{t('govern2.usage', { n, max: cap })}</span> : undefined}
      />
      {conns.data && n === 0 && <p className="text-sm text-ink-500">{t('govern2.catalogs.empty')}</p>}
      {n > 0 && (
        <ul aria-label={t('govern2.catalogs.listAria')} className="space-y-1.5">
          {conns.data!.map((c) => (
            <li key={c.id} className="space-y-1 rounded-xl border border-[#ececef] bg-white px-3.5 py-2.5 dark:border-ink-800 dark:bg-ink-900">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-[13px] font-medium">{c.name}</span>
                <code className="text-xs text-ink-500">{t(`govern2.catalogs.kinds.${c.kind}`)}</code>
                <StatusChip tone={c.last_status === 'ok' ? 'success' : c.last_status === 'error' ? 'danger' : 'neutral'}>
                  {t(`govern2.catalogs.status.${c.last_status ?? 'none'}`)}
                </StatusChip>
                {isAdmin && (
                  <span className="ml-auto flex flex-wrap items-center gap-1.5">
                    <span className="flex items-center gap-1.5 text-xs">
                      {t('govern2.catalogs.enable')}
                      <Switch aria-label={`${t('govern2.catalogs.enable')} ${c.name}`} checked={c.enabled} onChange={(v) => patch.mutate({ id: c.id, enabled: v })} />
                    </span>
                    <Button variant="ghost" disabled={test.isPending} onClick={() => test.mutate(c.id)}>{t('govern2.catalogs.test')}</Button>
                    <Button variant="ghost" disabled={sync.isPending} onClick={() => sync.mutate(c.id)}>
                      {sync.isPending && sync.variables === c.id ? t('govern2.catalogs.syncing') : t('govern2.catalogs.sync')}
                    </Button>
                    <Button variant="ghost" aria-label={t('govern2.catalogs.removeAria', { name: c.name })} onClick={() => ask({ kind: 'remove', name: c.name, onConfirm: () => remove.mutate(c.id) })}>
                      {t('govern2.catalogs.remove')}
                    </Button>
                  </span>
                )}
              </div>
              {c.last_sync_at && <p className="text-xs text-ink-500">{t('govern2.catalogs.lastSync', { when: formatDateTime(c.last_sync_at) })}</p>}
              {c.last_summary && (
                <p className="text-xs text-ink-500">
                  {Object.entries(c.last_summary)
                    .map(([k, v]) => `${t(`govern2.catalogs.summary.${k}`, { defaultValue: k })}: ${formatInteger(v)}`)
                    .join(' · ')}
                </p>
              )}
              {c.last_error && <p className="text-xs text-red-600 dark:text-red-400">{c.last_error}</p>}
              {msg[c.id] && (
                <p role="status" className={`text-xs ${msg[c.id]!.ok ? 'text-success-700 dark:text-success-500' : 'text-red-600 dark:text-red-400'}`}>
                  {msg[c.id]!.text}
                </p>
              )}
            </li>
          ))}
        </ul>
      )}
      {isAdmin && (
        <form
          className="grid gap-2 rounded-xl border border-dashed border-ink-300 p-3 md:grid-cols-2 dark:border-ink-700"
          onSubmit={(e) => {
            e.preventDefault();
            if (catalogFormValid(form)) create.mutate();
          }}
        >
          <h3 className="text-[13px] font-medium md:col-span-2">{t('govern2.catalogs.add')}</h3>
          {field('g2-cat-kind', t('govern2.catalogs.kind'), (
            <Select
              id="g2-cat-kind"
              options={(['unity_catalog', 'purview'] as const).map((k) => ({ value: k, label: t(`govern2.catalogs.kinds.${k}`) }))}
              value={form.kind}
              onChange={(v) => set('kind', v as CatalogKind)}
            />
          ))}
          {text('g2-cat-name', t('govern2.catalogs.name'), 'name')}
          {unity ? (
            <>
              {text('g2-cat-host', t('govern2.catalogs.host'), 'host')}
              {text('g2-cat-catalog', t('govern2.catalogs.catalog'), 'catalog')}
              {text('g2-cat-schema', t('govern2.catalogs.schema'), 'schema')}
            </>
          ) : (
            <>
              {text('g2-cat-endpoint', t('govern2.catalogs.endpoint'), 'endpoint')}
              {text('g2-cat-tenant', t('govern2.catalogs.tenantId'), 'tenantId')}
              {text('g2-cat-client', t('govern2.catalogs.clientId'), 'clientId')}
            </>
          )}
          {field('g2-cat-secret', unity ? t('govern2.catalogs.secretUnity') : t('govern2.catalogs.secretPurview'), (
            <input id="g2-cat-secret" type="password" autoComplete="off" className="input" value={form.secret} onChange={(e) => set('secret', e.target.value)} />
          ))}
          {unity && <p className="hint md:col-span-2">{t('govern2.catalogs.unityNote')}</p>}
          <div className="md:col-span-2">
            <Button type="submit" variant="primary" disabled={!catalogFormValid(form) || create.isPending}>{t('govern2.catalogs.create')}</Button>
          </div>
        </form>
      )}
      {err && <ErrorBanner error={err} />}
    </section>
    </>
  );
}
