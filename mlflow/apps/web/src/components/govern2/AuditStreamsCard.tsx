import { useState, type ReactNode } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { billingApi } from '@/api/endpoints';
import { govern2Api, type SinkKind } from '@/api/govern2';
import { StatusChip } from '@/components/deploy/StatusChip';
import { Button } from '@/components/ui/Button';
import { Select } from '@/components/ui/Select';
import { Switch } from '@/components/ui/Switch';
import { SectionHeader } from '@/components/ui/SectionHeader';
import { formatDateTime, formatInteger } from '@/i18n/format';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { EMPTY_SINK_FORM, buildSinkBody, sinkFormValid, type SinkForm } from './govern2.helpers';
import { ErrorBanner } from '@/components/ui/ErrorBanner';
import { useConfirmAction } from '@/components/useConfirmAction';

const KINDS: SinkKind[] = ['syslog', 'http', 's3'];

/** Audit log streams to a SIEM (syslog, HTTPS) or to S3 with Object Lock. */
export function AuditStreamsCard() {
  const { ask, dialog } = useConfirmAction();
  const { wsId = '' } = useParams<{ wsId: string }>();
  const { t } = useTranslation('models');
  const { isAdmin } = useWorkspaceAccess(wsId);
  const qc = useQueryClient();
  const key = ['audit-sinks', wsId];
  const sinks = useQuery({ queryKey: key, queryFn: () => govern2Api.sinks.list(wsId), retry: false });
  const billing = useQuery({ queryKey: ['billing', wsId], queryFn: () => billingApi.get(wsId), enabled: !!wsId });
  const cap = billing.data?.limits?.max_audit_sinks ?? null;
  const [form, setForm] = useState<SinkForm>(EMPTY_SINK_FORM);
  const [msg, setMsg] = useState<Record<string, { ok: boolean; text: string }>>({});
  const set = <K extends keyof SinkForm>(k: K, v: SinkForm[K]) => setForm((f) => ({ ...f, [k]: v }));
  const refresh = () => qc.invalidateQueries({ queryKey: key });
  const say = (id: string, ok: boolean, text: string) => setMsg((m) => ({ ...m, [id]: { ok, text } }));

  const create = useMutation({
    mutationFn: () => govern2Api.sinks.create(wsId, buildSinkBody(form)),
    onSuccess: () => {
      setForm(EMPTY_SINK_FORM);
      void refresh();
    },
  });
  const patch = useMutation({
    mutationFn: (v: { id: string; enabled: boolean }) => govern2Api.sinks.patch(v.id, { enabled: v.enabled }),
    onSuccess: refresh,
  });
  const remove = useMutation({ mutationFn: (id: string) => govern2Api.sinks.remove(id), onSuccess: refresh });
  const test = useMutation({
    mutationFn: (id: string) => govern2Api.sinks.test(id).then((r) => ({ id, r })),
    onSuccess: ({ id, r }) => say(id, r.ok, r.ok ? t('govern2.sinks.testOk') : t('govern2.sinks.testFail', { error: r.error ?? '' })),
  });
  const ship = useMutation({
    mutationFn: (id: string) => govern2Api.sinks.ship(id).then((r) => ({ id, r })),
    onSuccess: ({ id, r }) => {
      say(id, !r.error, r.error ? t('govern2.sinks.shipFail', { error: r.error }) : t('govern2.sinks.shipped', { n: r.shipped }));
      void refresh();
    },
  });
  const err = create.error ?? patch.error ?? remove.error ?? test.error ?? ship.error ?? sinks.error;
  const n = sinks.data?.length ?? 0;
  const field = (id: string, label: string, el: ReactNode) => (
    <div>
      <label className="field" htmlFor={id}>{label}</label>
      {el}
    </div>
  );
  const text = (id: string, label: string, k: keyof SinkForm, extra: { type?: string; secret?: boolean } = {}) =>
    field(
      id,
      label,
      <input
        id={id}
        type={extra.type ?? 'text'}
        autoComplete={extra.secret ? 'off' : undefined}
        className="input"
        value={form[k]}
        onChange={(e) => set(k, e.target.value as never)}
      />,
    );

  return (
    <>
      {dialog}
    <section aria-labelledby="g2-sinks" className="space-y-3">
      <SectionHeader
        id="g2-sinks"
        title={t('govern2.sinks.title')}
        description={t('govern2.sinks.subtitle')}
        action={cap != null ? <span className="text-xs text-ink-500">{t('govern2.usage', { n, max: cap })}</span> : undefined}
      />
      {sinks.data && n === 0 && <p className="text-sm text-ink-500">{t('govern2.sinks.empty')}</p>}
      {n > 0 && (
        <ul aria-label={t('govern2.sinks.listAria')} className="space-y-1.5">
          {sinks.data!.map((s) => (
            <li key={s.id} className="space-y-1 rounded-xl border border-[#ececef] bg-white px-3.5 py-2.5 dark:border-ink-800 dark:bg-ink-900">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-[13px] font-medium">{s.name}</span>
                <code className="text-xs text-ink-500">{t(`govern2.sinks.kinds.${s.kind}`)}</code>
                <StatusChip tone={s.last_status === 'ok' ? 'success' : s.last_status === 'error' ? 'danger' : 'neutral'}>
                  {t(`govern2.sinks.status.${s.last_status ?? 'none'}`)}
                </StatusChip>
                {isAdmin && (
                  <span className="ml-auto flex flex-wrap items-center gap-1.5">
                    <span className="flex items-center gap-1.5 text-xs">
                      {t('govern2.sinks.enable')}
                      <Switch aria-label={`${t('govern2.sinks.enable')} ${s.name}`} checked={s.enabled} onChange={(v) => patch.mutate({ id: s.id, enabled: v })} />
                    </span>
                    <Button variant="ghost" disabled={test.isPending} onClick={() => test.mutate(s.id)}>{t('govern2.sinks.test')}</Button>
                    <Button variant="ghost" disabled={ship.isPending} onClick={() => ship.mutate(s.id)}>{t('govern2.sinks.ship')}</Button>
                    <Button variant="ghost" aria-label={t('govern2.sinks.removeAria', { name: s.name })} onClick={() => ask({ kind: 'remove', name: s.name, onConfirm: () => remove.mutate(s.id) })}>
                      {t('govern2.sinks.remove')}
                    </Button>
                  </span>
                )}
              </div>
              <p className="text-xs text-ink-500">
                {t('govern2.sinks.total', { n: formatInteger(s.shipped_total) })}
                {s.last_ship_at ? ` · ${t('govern2.sinks.lastShip', { when: formatDateTime(s.last_ship_at) })}` : ''}
              </p>
              {s.last_error && <p className="text-xs text-red-600 dark:text-red-400">{s.last_error}</p>}
              {msg[s.id] && (
                <p role="status" className={`text-xs ${msg[s.id]!.ok ? 'text-success-700 dark:text-success-500' : 'text-red-600 dark:text-red-400'}`}>
                  {msg[s.id]!.text}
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
            if (sinkFormValid(form)) create.mutate();
          }}
        >
          <h3 className="text-[13px] font-medium md:col-span-2">{t('govern2.sinks.add')}</h3>
          {field('g2-sink-kind', t('govern2.sinks.kind'), (
            <Select id="g2-sink-kind" options={KINDS.map((k) => ({ value: k, label: t(`govern2.sinks.kinds.${k}`) }))} value={form.kind} onChange={(v) => set('kind', v as SinkKind)} />
          ))}
          {text('g2-sink-name', t('govern2.sinks.name'), 'name')}
          {form.kind === 'syslog' && (
            <>
              {text('g2-sink-host', t('govern2.sinks.host'), 'host')}
              {text('g2-sink-port', t('govern2.sinks.port'), 'port')}
              {field('g2-sink-proto', t('govern2.sinks.protocol'), (
                <Select id="g2-sink-proto" options={[{ value: 'udp', label: 'UDP' }, { value: 'tcp', label: 'TCP' }]} value={form.protocol} onChange={(v) => set('protocol', v as 'udp' | 'tcp')} />
              ))}
            </>
          )}
          {form.kind === 'http' && (
            <>
              {text('g2-sink-url', t('govern2.sinks.url'), 'url')}
              {field('g2-sink-style', t('govern2.sinks.style'), (
                <Select id="g2-sink-style" options={[{ value: 'json', label: t('govern2.sinks.styles.json') }, { value: 'splunk_hec', label: t('govern2.sinks.styles.splunk_hec') }]} value={form.style} onChange={(v) => set('style', v as 'json' | 'splunk_hec')} />
              ))}
              {text('g2-sink-token', t('govern2.sinks.token'), 'token', { type: 'password', secret: true })}
            </>
          )}
          {form.kind === 's3' && (
            <>
              {text('g2-sink-bucket', t('govern2.sinks.bucket'), 'bucket')}
              {text('g2-sink-prefix', t('govern2.sinks.prefix'), 'prefix')}
              {text('g2-sink-region', t('govern2.sinks.region'), 'region')}
              {text('g2-sink-endpoint', t('govern2.sinks.endpointUrl'), 'endpointUrl')}
              {field('g2-sink-lock', t('govern2.sinks.lockMode'), (
                <Select id="g2-sink-lock" options={(['COMPLIANCE', 'GOVERNANCE'] as const).map((m) => ({ value: m, label: t(`govern2.sinks.lockModes.${m}`) }))} value={form.lockMode} onChange={(v) => set('lockMode', v as 'COMPLIANCE' | 'GOVERNANCE')} />
              ))}
              {text('g2-sink-days', t('govern2.sinks.retentionDays'), 'retentionDays')}
              {text('g2-sink-akid', t('govern2.sinks.accessKeyId'), 'accessKeyId', { secret: true })}
              {text('g2-sink-sak', t('govern2.sinks.secretAccessKey'), 'secretAccessKey', { type: 'password', secret: true })}
              <p className="hint md:col-span-2">{t('govern2.sinks.s3Note')}</p>
            </>
          )}
          {field('g2-sink-start', t('govern2.sinks.start'), (
            <Select id="g2-sink-start" options={[{ value: 'now', label: t('govern2.sinks.starts.now') }, { value: 'beginning', label: t('govern2.sinks.starts.beginning') }]} value={form.start} onChange={(v) => set('start', v as 'now' | 'beginning')} />
          ))}
          <div className="md:col-span-2">
            <Button type="submit" variant="primary" disabled={!sinkFormValid(form) || create.isPending}>{t('govern2.sinks.create')}</Button>
          </div>
        </form>
      )}
      {err && <ErrorBanner error={err} />}
    </section>
    </>
  );
}
