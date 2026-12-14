import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { billingApi } from '@/api/endpoints';
import { govern2Api } from '@/api/govern2';
import { Button } from '@/components/ui/Button';
import { Switch } from '@/components/ui/Switch';
import { SectionHeader } from '@/components/ui/SectionHeader';
import { CodeBox } from '@/components/ui/CodeBox';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { ErrorBanner } from '@/components/ui/ErrorBanner';
import { useConfirmAction } from '@/components/useConfirmAction';

/** Which installations' signed bundles this workspace accepts, and whether they need independent validation. */
export function TrustedInstallationsCard() {
  const { ask, dialog } = useConfirmAction();
  const { wsId = '' } = useParams<{ wsId: string }>();
  const { t } = useTranslation('models');
  const { isAdmin } = useWorkspaceAccess(wsId);
  const qc = useQueryClient();
  const settingsKey = ['transfer-settings', wsId];
  const keysKey = ['transfer-keys', wsId];
  const settings = useQuery({ queryKey: settingsKey, queryFn: () => govern2Api.transfers.settings(wsId), retry: false });
  const keys = useQuery({ queryKey: keysKey, queryFn: () => govern2Api.transfers.keys(wsId), retry: false });
  const billing = useQuery({ queryKey: ['billing', wsId], queryFn: () => billingApi.get(wsId), enabled: !!wsId });
  const cap = billing.data?.limits?.max_model_transfers_per_day ?? null;
  const [label, setLabel] = useState('');
  const [pub, setPub] = useState('');

  const save = useMutation({
    mutationFn: (v: boolean) => govern2Api.transfers.saveSettings(wsId, v),
    onSuccess: (d) => qc.setQueryData(settingsKey, d),
  });
  const add = useMutation({
    mutationFn: () => govern2Api.transfers.addKey(wsId, { public_key: pub.trim(), label: label.trim() }),
    onSuccess: () => {
      setLabel('');
      setPub('');
      void qc.invalidateQueries({ queryKey: keysKey });
    },
  });
  const remove = useMutation({
    mutationFn: (id: string) => govern2Api.transfers.removeKey(wsId, id),
    onSuccess: () => qc.invalidateQueries({ queryKey: keysKey }),
  });
  const s = settings.data;
  const err = save.error ?? add.error ?? remove.error ?? settings.error ?? keys.error;

  return (
    <>
      {dialog}
    <section aria-labelledby="g2-trust" className="space-y-3">
      <SectionHeader id="g2-trust" title={t('govern2.trust.title')} description={t('govern2.trust.subtitle')} />
      <div className="flex items-center justify-between gap-3 rounded-xl border border-[#ececef] bg-white px-3.5 py-3 dark:border-ink-800 dark:bg-ink-900">
        <div>
          <p id="g2-trust-req" className="text-[13px] font-medium">{t('govern2.trust.requireSource')}</p>
          <p className="text-xs text-ink-500">{t('govern2.trust.requireSourceNote')}</p>
        </div>
        <Switch
          aria-label={t('govern2.trust.requireSource')}
          checked={s?.require_validated_source ?? false}
          disabled={!isAdmin || !s || save.isPending}
          onChange={(v) => save.mutate(v)}
        />
      </div>
      {s && (
        <div className="space-y-1">
          <p className="text-[13px] font-medium">{t('govern2.trust.ownKey')}</p>
          <CodeBox raw>{s.public_key.public_key}</CodeBox>
          <p className="hint">{t('govern2.trust.ownKeyNote')} ({s.public_key.key_id})</p>
          <p className="text-xs text-ink-500">
            {t('govern2.trust.importsToday', { n: s.imports_today })}
            {cap != null ? ` · ${t('govern2.usage', { n: s.imports_today, max: cap })}` : ''}
          </p>
        </div>
      )}
      {keys.data && keys.data.length === 0 && <p className="text-sm text-ink-500">{t('govern2.trust.empty')}</p>}
      {keys.data && keys.data.length > 0 && (
        <ul aria-label={t('govern2.trust.listAria')} className="space-y-1.5">
          {keys.data.map((k) => (
            <li key={k.id} className="flex flex-wrap items-center gap-2 rounded-xl border border-[#ececef] bg-white px-3.5 py-2 dark:border-ink-800 dark:bg-ink-900">
              <span className="text-[13px] font-medium">{k.label}</span>
              <code className="text-xs text-ink-500">{k.key_id}</code>
              {isAdmin && (
                <Button
                  variant="ghost"
                  className="ml-auto"
                  aria-label={t('govern2.trust.removeAria', { label: k.label })}
                  onClick={() => ask({ kind: 'remove', name: k.label, onConfirm: () => remove.mutate(k.id) })}
                >
                  {t('govern2.trust.remove')}
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
      {isAdmin && (
        <form
          className="grid gap-2 md:grid-cols-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (label.trim() && pub.trim()) add.mutate();
          }}
        >
          <div>
            <label className="field" htmlFor="g2-key-label">{t('govern2.trust.label')}</label>
            <input id="g2-key-label" className="input" value={label} onChange={(e) => setLabel(e.target.value)} />
          </div>
          <div>
            <label className="field" htmlFor="g2-key-pub">{t('govern2.trust.publicKey')}</label>
            <input id="g2-key-pub" className="input font-mono" value={pub} onChange={(e) => setPub(e.target.value)} />
          </div>
          <div className="md:col-span-2">
            <Button type="submit" variant="primary" disabled={!label.trim() || !pub.trim() || add.isPending}>
              {t('govern2.trust.add')}
            </Button>
          </div>
        </form>
      )}
      {err && <ErrorBanner error={err} />}
    </section>
    </>
  );
}
