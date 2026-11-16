/**
 * /workspaces/:wsId/webhooks — outgoing event-hook subscriptions.
 *
 * v1: list / create / toggle / delete / test. Each subscription gets a
 * shared secret used for HMAC-SHA256 signing of delivery bodies. The
 * server stores the secret encrypted at rest.
 */

import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { webhooksApi, type Webhook } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { Pagination } from '@/components/ui/Pagination';
import { clampPage, paginate } from '@/components/ui/paginate';
import { PageHeader } from '@/components/ui/PageHeader';
import { formatDateTime } from '@/i18n/format';

const EVENT_TYPES = [
  'run.succeeded',
  'run.failed',
  'run.cancelled',
  'deployment.created',
  'deployment.deleted',
  'deployment.rollback',
  'drift.alert',
  'retrain.decision',
  'schedule.failed',
];

export function Webhooks() {
  const { wsId } = useParams<{ wsId: string }>();
  const workspaceId = wsId ?? '';
  const qc = useQueryClient();
  const { t } = useTranslation('automation');

  const list = useQuery({
    queryKey: ['workspaces', workspaceId, 'webhooks'],
    queryFn: () => webhooksApi.list(workspaceId),
    enabled: !!workspaceId,
  });

  const patch = useMutation({
    mutationFn: (vars: { id: string; enabled: boolean }) =>
      webhooksApi.patch(vars.id, { enabled: vars.enabled }),
    onSuccess: () =>
      qc.invalidateQueries({ queryKey: ['workspaces', workspaceId, 'webhooks'] }),
  });

  const remove = useMutation({
    mutationFn: (id: string) => webhooksApi.remove(id),
    onSuccess: () =>
      qc.invalidateQueries({ queryKey: ['workspaces', workspaceId, 'webhooks'] }),
  });

  const test = useMutation({
    mutationFn: (id: string) => webhooksApi.test(id),
    onSuccess: () =>
      qc.invalidateQueries({ queryKey: ['workspaces', workspaceId, 'webhooks'] }),
  });

  const [page, setPage] = useState(0);

  return (
    <div className="space-y-6">
      <PageHeader
        title={t('webhooks.title')}
        subtitle={t('webhooks.subtitle')}
      />

      <div className="grid grid-cols-1 items-start gap-6 xl:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
        <NewWebhookForm workspaceId={workspaceId} />

      <section>
        <h2 className="h-section mb-4">{t('webhooks.subscriptionsTitle')}</h2>
        {list.isPending ? (
          <div className="card text-sm text-ink-500">{t('states.loading', { ns: 'common' })}</div>
        ) : !list.data || list.data.items.length === 0 ? (
          <div className="rounded-xl border border-dashed border-ink-300 dark:border-ink-700 p-8 text-center text-sm text-ink-500">
            {t('webhooks.empty')}
          </div>
        ) : (
          <div className="card overflow-hidden p-0">
            <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-white text-ink-500 dark:bg-ink-900">
                <tr>
                  <th className="px-4 py-2 text-left font-medium">{t('webhooks.columns.url')}</th>
                  <th className="px-4 py-2 text-left font-medium">{t('webhooks.columns.events')}</th>
                  <th className="px-4 py-2 text-center font-medium">{t('webhooks.columns.secret')}</th>
                  <th className="px-4 py-2 text-left font-medium">{t('webhooks.columns.lastFired')}</th>
                  <th className="px-4 py-2 text-center font-medium">{t('webhooks.columns.enabled')}</th>
                  <th className="px-4 py-2 text-right font-medium">{t('webhooks.columns.actions')}</th>
                </tr>
              </thead>
              <tbody>
                {paginate(list.data.items, clampPage(page, list.data.items.length)).map((w: Webhook) => (
                  <tr
                    key={w.id}
                    className="border-t border-ink-200 dark:border-ink-800 hover:bg-ink-50 dark:hover:bg-ink-950/40"
                  >
                    <td
                      className="px-4 py-2 font-mono text-xs text-ink-800 dark:text-ink-200 max-w-md truncate"
                      title={w.url}
                    >
                      {w.url}
                    </td>
                    <td className="px-4 py-2 text-xs">
                      <div className="flex flex-wrap gap-1">
                        {w.event_types.map((e) => (
                          <span key={e} className="kbd">
                            {e}
                          </span>
                        ))}
                      </div>
                    </td>
                    <td className="px-4 py-2 text-center">
                      {w.has_secret ? (
                        <span className="pill-success" title={t('webhooks.signedTitle')}>
                          {t('webhooks.signed')}
                        </span>
                      ) : (
                        <span className="pill-warn" title={t('webhooks.unsignedTitle')}>
                          {t('webhooks.unsigned')}
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-2 text-xs">
                      {w.last_fired_at ? (
                        <div className="flex items-center gap-2">
                          {w.last_status_code && w.last_status_code < 400 ? (
                            <span className="pill-success">
                              {t('webhooks.httpStatus', { code: w.last_status_code })}
                            </span>
                          ) : (
                            <span className="pill-danger">
                              {t('webhooks.httpStatus', { code: w.last_status_code ?? '—' })}
                            </span>
                          )}
                          <span className="text-ink-500">
                            {formatDateTime(w.last_fired_at)}
                          </span>
                        </div>
                      ) : (
                        <span className="text-ink-500 dark:text-ink-400">{t('webhooks.never')}</span>
                      )}
                    </td>
                    <td className="px-4 py-2 text-center">
                      <input
                        type="checkbox"
                        checked={w.enabled}
                        disabled={patch.isPending}
                        onChange={(e) =>
                          patch.mutate({ id: w.id, enabled: e.target.checked })
                        }
                      />
                    </td>
                    <td className="px-4 py-2 text-right text-xs">
                      <button
                        className="text-accent-600 hover:underline"
                        disabled={test.isPending}
                        onClick={() => test.mutate(w.id)}
                      >
                        {t('webhooks.test')}
                      </button>
                      <span className="text-ink-300 mx-1">·</span>
                      <button
                        className="text-danger-700 dark:text-danger-400 hover:underline"
                        onClick={() => {
                          if (confirm(t('webhooks.deleteConfirm', { url: w.url }))) remove.mutate(w.id);
                        }}
                      >
                        {t('actions.delete', { ns: 'common' })}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            </div>
          </div>
        )}
        <Pagination
          page={clampPage(page, list.data?.items.length ?? 0)}
          total={list.data?.items.length ?? 0}
          onPage={setPage}
          className="mt-3"
        />
      </section>
      </div>
    </div>
  );
}

function NewWebhookForm({ workspaceId }: { workspaceId: string }) {
  const qc = useQueryClient();
  const { t } = useTranslation('automation');
  const [url, setUrl] = useState('');
  const [secret, setSecret] = useState('');
  const [selected, setSelected] = useState<Set<string>>(
    new Set(['run.succeeded', 'drift.alert']),
  );

  const create = useMutation({
    mutationFn: () =>
      webhooksApi.create(workspaceId, {
        url,
        event_types: Array.from(selected),
        secret: secret || undefined,
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['workspaces', workspaceId, 'webhooks'] });
      setUrl('');
      setSecret('');
    },
  });

  return (
    <section className="card">
      <h2 className="text-sm font-medium text-ink-900 dark:text-ink-50 mb-3">{t('webhooks.newTitle')}</h2>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        <div>
          <label className="field" htmlFor="url">{t('webhooks.urlLabel')}</label>
          <input
            id="url"
            className="input"
            placeholder={t('webhooks.urlPlaceholder')}
            value={url}
            onChange={(e) => setUrl(e.target.value)}
          />
        </div>
        <div>
          <label className="field" htmlFor="secret">
            {t('webhooks.secretLabel')}
          </label>
          <input
            id="secret"
            className="input"
            type="password"
            value={secret}
            onChange={(e) => setSecret(e.target.value)}
            placeholder={t('webhooks.secretPlaceholder')}
          />
        </div>
        <div className="md:col-span-2">
          <div className="field mb-2">{t('webhooks.eventTypesLabel')}</div>
          <div className="grid grid-cols-2 md:grid-cols-3 gap-1.5">
            {EVENT_TYPES.map((e) => {
              const checked = selected.has(e);
              return (
                <label
                  key={e}
                  className="flex items-center gap-2 text-xs cursor-pointer"
                >
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={() => {
                      const next = new Set(selected);
                      if (checked) next.delete(e);
                      else next.add(e);
                      setSelected(next);
                    }}
                  />
                  <code className="text-ink-700 dark:text-ink-200">{e}</code>
                </label>
              );
            })}
          </div>
        </div>
      </div>
      <div className="mt-3 flex items-center gap-3">
        <button
          className="btn-primary"
          disabled={
            !url.trim() ||
            selected.size === 0 ||
            (secret.length > 0 && secret.length < 8) ||
            create.isPending
          }
          onClick={() => create.mutate()}
        >
          {create.isPending ? t('webhooks.submitting') : t('webhooks.submit')}
        </button>
        {create.error && (
          <p className="error">{errorMessage(create.error)}</p>
        )}
      </div>
    </section>
  );
}
