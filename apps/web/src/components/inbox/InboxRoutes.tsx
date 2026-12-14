import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { actionsApi, billingApi } from '@/api/endpoints';
import { inboxApi, INBOX_CATEGORIES, type InboxCategory, type Severity } from '@/api/inbox';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { Switch } from '@/components/ui/Switch';
import { dyn } from './inbox.helpers';
import { useConfirmAction } from '@/components/useConfirmAction';

const FIELD =
  'w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100';
const LABEL = 'mb-1 inline-flex items-center gap-1 text-[12px] font-medium text-ink-600 dark:text-ink-300';
const SEVERITIES: Severity[] = ['info', 'warning', 'error'];

/** Admins: send the workspace's events to Slack, Teams, PagerDuty or a webhook. */
export function InboxRoutes({ workspaceId, isAdmin }: { workspaceId: string; isAdmin: boolean }) {
  const { ask, dialog } = useConfirmAction();
  const { t: tt } = useTranslation('inbox');
  const t = dyn(tt);
  const qc = useQueryClient();
  const key = ['inbox-routes', workspaceId];
  const routes = useQuery({ queryKey: key, queryFn: () => inboxApi.routes.list(workspaceId), enabled: !!workspaceId && isAdmin, retry: false });
  const dests = useQuery({
    queryKey: ['action-destinations', workspaceId],
    queryFn: () => actionsApi.destinations(workspaceId),
    enabled: !!workspaceId && isAdmin,
    retry: false,
  });
  const billing = useQuery({ queryKey: ['billing', workspaceId], queryFn: () => billingApi.get(workspaceId), enabled: !!workspaceId && isAdmin });
  const cap = billing.data?.limits?.max_inbox_routes ?? null;

  const [name, setName] = useState('');
  const [destination, setDestination] = useState('');
  const [minSeverity, setMinSeverity] = useState<Severity>('warning');
  const [cats, setCats] = useState<InboxCategory[]>([]);
  const [testMsg, setTestMsg] = useState<Record<string, { ok: boolean }>>({});
  const refresh = () => qc.invalidateQueries({ queryKey: key });

  const create = useMutation({
    mutationFn: () =>
      inboxApi.routes.create(workspaceId, { name: name.trim(), destination_id: destination, categories: cats, min_severity: minSeverity }),
    onSuccess: () => {
      setName('');
      setDestination('');
      setCats([]);
      void refresh();
    },
  });
  const patch = useMutation({
    mutationFn: (v: { id: string; enabled: boolean }) => inboxApi.routes.patch(v.id, { enabled: v.enabled }),
    onSuccess: refresh,
  });
  const remove = useMutation({ mutationFn: (id: string) => inboxApi.routes.remove(id), onSuccess: refresh });
  const test = useMutation({
    mutationFn: (id: string) => inboxApi.routes.test(id).then((r) => ({ id, r })),
    onSuccess: ({ id, r }) => {
      setTestMsg((m) => ({ ...m, [id]: { ok: r.status === 'sent' } }));
      void refresh();
    },
  });

  if (!isAdmin) return <p className="text-[13px] text-ink-500">{t('routes.adminOnly')}</p>;
  const rows = routes.data ?? [];
  const destinations = dests.data ?? [];
  const err = create.error ?? patch.error ?? remove.error ?? test.error;

  return (
    <>
      {dialog}
    <section aria-label={t('routes.title')} className="space-y-4">
      <div>
        <h2 className="inline-flex items-center gap-1 text-[14px] font-semibold text-ink-900 dark:text-ink-50">
          {t('routes.title')}
          <HelpTip id="inbox.route" />
        </h2>
        <p className="text-[12px] text-ink-600 dark:text-ink-300">{t('routes.lead')}</p>
        {cap !== null && <p className="text-[11px] text-ink-500">{t('routes.cap', { used: rows.length, cap })}</p>}
      </div>
      {routes.isError ? (
        <p role="alert" className="text-[13px] text-danger-700 dark:text-danger-500">
          {t('routes.error')}
        </p>
      ) : rows.length === 0 ? (
        <p className="text-[13px] text-ink-500">{t('routes.empty')}</p>
      ) : (
        <ul className="divide-y divide-ink-100 dark:divide-ink-800" data-testid="routes-list">
          {rows.map((r) => (
            <li key={r.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
              <div className="min-w-0">
                <p className="truncate text-[13px] font-medium text-ink-900 dark:text-ink-50">{r.name}</p>
                <p className="text-[11px] text-ink-500">
                  {[
                    r.destination ? `${r.destination.name} (${r.destination.kind})` : '',
                    t(`severity.${r.min_severity}`),
                    r.categories.length ? r.categories.map((c) => t(`categories.${c}`)).join(', ') : t('routes.allKinds'),
                    t('routes.sent', { count: r.sent_count }),
                    r.last_status ? t('routes.last', { status: r.last_status }) : '',
                  ]
                    .filter(Boolean)
                    .join(' · ')}
                </p>
                {testMsg[r.id] && (
                  <p role="status" className="text-[11px] text-ink-600">
                    {testMsg[r.id].ok ? t('routes.testSent') : t('routes.testFailed')}
                  </p>
                )}
              </div>
              <div className="flex items-center gap-2">
                <Switch
                  aria-label={`${r.name}: ${t('routes.enabled')}`}
                  checked={r.enabled}
                  onChange={(v) => patch.mutate({ id: r.id, enabled: v })}
                />
                <Button disabled={test.isPending} onClick={() => test.mutate(r.id)}>
                  {t('routes.test')}
                </Button>
                <Button disabled={remove.isPending} onClick={() => ask({ kind: 'remove', onConfirm: () => remove.mutate(r.id) })}>
                  {t('routes.remove')}
                </Button>
              </div>
            </li>
          ))}
        </ul>
      )}
      {destinations.length === 0 && !dests.isLoading ? (
        <p className="text-[13px] text-ink-500">{t('routes.noDestinations')}</p>
      ) : (
        <form
          className="grid max-w-xl gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            if (name.trim() && destination) create.mutate();
          }}
        >
          <div>
            <label htmlFor="route-name" className={LABEL}>
              {t('routes.name')}
            </label>
            <input id="route-name" className={FIELD} value={name} maxLength={120} onChange={(e) => setName(e.target.value)} />
          </div>
          <div>
            <label htmlFor="route-destination" className={LABEL}>
              {t('routes.destination')}
            </label>
            <Select
              id="route-destination"
              value={destination}
              onChange={setDestination}
              options={[
                { value: '', label: t('routes.noDestination') },
                ...destinations.map((d) => ({ value: d.id, label: `${d.name} (${d.kind})` })),
              ]}
            />
          </div>
          <div>
            <label htmlFor="route-severity" className={LABEL}>
              {t('routes.minSeverity')}
              <HelpTip id="inbox.severity" />
            </label>
            <Select
              id="route-severity"
              value={minSeverity}
              onChange={(v) => setMinSeverity(v as Severity)}
              options={SEVERITIES.map((s) => ({ value: s, label: t(`severity.${s}`) }))}
            />
          </div>
          <fieldset>
            <legend className={LABEL}>
              {t('routes.kinds')}
              <HelpTip id="inbox.categories" />
            </legend>
            <div className="flex flex-wrap gap-3">
              {INBOX_CATEGORIES.map((c) => (
                <label key={c} className="inline-flex items-center gap-1.5 text-[13px]">
                  <input
                    type="checkbox"
                    checked={cats.includes(c)}
                    onChange={(e) => setCats((cur) => (e.target.checked ? [...cur, c] : cur.filter((x) => x !== c)))}
                  />
                  {t(`categories.${c}`)}
                </label>
              ))}
            </div>
          </fieldset>
          <div>
            <Button type="submit" variant="primary" disabled={create.isPending || !name.trim() || !destination}>
              {t('routes.create')}
            </Button>
          </div>
        </form>
      )}
      {err && (
        <p role="alert" className="text-[13px] text-danger-700 dark:text-danger-500">
          {errorMessage(err)}
        </p>
      )}
    </section>
    </>
  );
}
