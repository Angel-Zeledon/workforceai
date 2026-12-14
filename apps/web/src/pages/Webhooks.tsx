/**
 * /workspaces/:wsId/webhooks — outgoing event-hook subscriptions.
 *
 * v1: list / create / toggle / delete / test. Each subscription gets a
 * shared secret used for HMAC-SHA256 signing of delivery bodies. The
 * server stores the secret encrypted at rest. Every action reports its
 * outcome inline (the "Test" button in particular shows the HTTP answer).
 */

import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { EmptyState } from '@/components/ui/EmptyState';
import type { TFunction } from 'i18next';
import { CircleAlert, CircleCheck, Webhook as WebhookIcon } from 'lucide-react';
import { webhooksApi, type Webhook } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { ConfirmDeleteDialog } from '@/components/automation/ConfirmDeleteDialog';
import { StatusChip } from '@/components/deploy/StatusChip';
import { Pagination } from '@/components/ui/Pagination';
import { clampPage, paginate } from '@/components/ui/paginate';
import { SectionHeader } from '@/components/ui/SectionHeader';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { formatDateTime } from '@/i18n/format';
import { ErrorBanner } from '@/components/ui/ErrorBanner';

const EVENT_TYPES = [
  'run.succeeded',
  'run.failed',
  'run.cancelled',
  'deployment.created',
  'deployment.deleted',
  'deployment.rollback',
  'deployment.decision_rule_recalibrated',
  'drift.alert',
  'genai.alert',
  'retrain.decision',
  'schedule.failed',
  'deployment.slo_breached',
  'deployment.slo_recovered',
  'deployment.rollout_started',
  'deployment.rollout_completed',
  'deployment.rollout_rolled_back',
  'async_prediction.finished',
  'deploy_target.deployed',
  'deploy_target.failed',
  'deploy_target.rolled_back',
  'registry.version_created',
  'registry.version_imported',
  'registry.stage_changed',
  'registry.alias_moved',
  'registry.alias_removed',
  'registry.approval_requested',
  'registry.approval_decided',
  'agent.run_finished',
  'agent.approval_requested',
  'agent.published',
];

/** True for an absolute http(s) URL with a host: what the API accepts. */
// eslint-disable-next-line react-refresh/only-export-components
export function isHttpUrl(value: string): boolean {
  try {
    const u = new URL(value.trim());
    return (u.protocol === 'http:' || u.protocol === 'https:') && u.host !== '';
  } catch {
    return false;
  }
}

/** Sentence for a failed delivery; falls back to the server's text. */
function lastErrorText(t: TFunction<'automation'>, w: Webhook): string | null {
  if (!w.last_error) return null;
  const code = w.last_error_code;
  if (code === 'webhook_http_error' || code === 'webhook_unreachable') {
    return t(`webhooks.errors.${code}`, { ...(w.last_error_params ?? {}) });
  }
  return w.last_error;
}

type Notice = { tone: 'ok' | 'error'; text: string };

export function Webhooks() {
  const { wsId } = useParams<{ wsId: string }>();
  const workspaceId = wsId ?? '';
  const qc = useQueryClient();
  const { t } = useTranslation('automation');
  // Writes are admin-only on the API; stay optimistic while the role loads.
  const access = useWorkspaceAccess(workspaceId);
  const canManage = access.isLoading || access.isAdmin;
  const [notice, setNotice] = useState<Notice | null>(null);
  const [deleting, setDeleting] = useState<Webhook | null>(null);

  const list = useQuery({
    queryKey: ['workspaces', workspaceId, 'webhooks'],
    queryFn: () => webhooksApi.list(workspaceId),
    enabled: !!workspaceId,
  });
  const refresh = () => qc.invalidateQueries({ queryKey: ['workspaces', workspaceId, 'webhooks'] });

  const patch = useMutation({
    mutationFn: (vars: { w: Webhook; enabled: boolean }) =>
      webhooksApi.patch(vars.w.id, { enabled: vars.enabled }),
    onSuccess: (_d, vars) => {
      setNotice({
        tone: 'ok',
        text: t(vars.enabled ? 'webhooks.notice.enabled' : 'webhooks.notice.disabled', { url: vars.w.url }),
      });
      return refresh();
    },
    onError: (e) => setNotice({ tone: 'error', text: errorMessage(e) }),
  });

  const remove = useMutation({
    mutationFn: (w: Webhook) => webhooksApi.remove(w.id),
    onSuccess: (_d, w) => {
      setDeleting(null);
      setNotice({ tone: 'ok', text: t('webhooks.notice.deleted', { url: w.url }) });
      return refresh();
    },
  });

  const test = useMutation({
    mutationFn: (w: Webhook) => webhooksApi.test(w.id),
    onSuccess: (res, w) => {
      const ok = !!res.last_status_code && res.last_status_code < 400 && !res.last_error;
      setNotice(
        ok
          ? { tone: 'ok', text: t('webhooks.notice.testOk', { url: w.url, code: res.last_status_code }) }
          : {
              tone: 'error',
              text: t('webhooks.notice.testFailed', {
                url: w.url,
                reason: lastErrorText(t, res) ?? t('webhooks.notice.noAnswer'),
              }),
            },
      );
      return refresh();
    },
    onError: (e, w) =>
      setNotice({ tone: 'error', text: t('webhooks.notice.testError', { url: w.url, error: errorMessage(e) }) }),
  });

  const [page, setPage] = useState(0);
  const items = list.data?.items ?? [];

  return (
    <div className="space-y-6">
      <SectionHeader title={t('webhooks.title')} description={t('webhooks.subtitle')} />

      <div role="status" aria-live="polite">
        {notice ? (
          <div
            className={`card flex items-start gap-2 text-sm ${
              notice.tone === 'error'
                ? 'text-danger-700 dark:text-danger-400'
                : 'text-ink-800 dark:text-ink-100'
            }`}
          >
            {notice.tone === 'error' ? (
              <CircleAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
            ) : (
              <CircleCheck className="mt-0.5 h-4 w-4 shrink-0 text-success-600" aria-hidden />
            )}
            <span className="min-w-0 break-words">{notice.text}</span>
          </div>
        ) : null}
      </div>

      <div className="grid grid-cols-1 items-start gap-6 2xl:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
        {canManage ? (
          <NewWebhookForm
            workspaceId={workspaceId}
            existingUrls={items.map((w) => w.url)}
            onCreated={(text) => setNotice({ tone: 'ok', text })} />
        ) : (
          <section className="card text-sm text-ink-600 dark:text-ink-300">{t('webhooks.adminOnly')}</section>
        )}

        <section>
          <h2 className="h-section mb-4">{t('webhooks.subscriptionsTitle')}</h2>
          {list.isPending ? (
            <div className="card text-sm text-ink-500">{t('states.loading', { ns: 'common' })}</div>
          ) : list.error ? (
            <div className="card flex flex-wrap items-center gap-3 text-sm text-danger-700 dark:text-danger-400">
              <span>{errorMessage(list.error)}</span>
              <button type="button" className="btn-secondary" onClick={() => list.refetch()}>
                {t('actions.retry', { ns: 'common' })}
              </button>
            </div>
          ) : items.length === 0 ? (
            <EmptyState icon={WebhookIcon} title={t('webhooks.emptyTitle')} description={t('webhooks.empty')} />
          ) : (
            <div className="card overflow-hidden p-0">
              <div className="overflow-x-auto table-scroll">
                <table className="w-full text-sm">
                  <thead className="bg-white text-ink-500 dark:bg-ink-900">
                    <tr>
                      <th className="px-4 py-2 text-left font-medium">{t('webhooks.columns.url')}</th>
                      <th className="px-4 py-2 text-left font-medium"><WithHelp id="deploy.webhookEvents">{t('webhooks.columns.events')}</WithHelp></th>
                      <th className="px-4 py-2 text-center font-medium"><WithHelp id="deploy.webhookSecret">{t('webhooks.columns.secret')}</WithHelp></th>
                      <th className="px-4 py-2 text-left font-medium">{t('webhooks.columns.lastFired')}</th>
                      <th className="px-4 py-2 text-center font-medium">{t('webhooks.columns.enabled')}</th>
                      {canManage ? (
                        <th className="px-4 py-2 text-right font-medium">{t('webhooks.columns.actions')}</th>
                      ) : null}
                    </tr>
                  </thead>
                  <tbody>
                    {paginate(items, clampPage(page, items.length)).map((w: Webhook) => {
                      const why = lastErrorText(t, w);
                      const ok = !!w.last_status_code && w.last_status_code < 400;
                      return (
                        <tr
                          key={w.id}
                          className="border-t border-ink-200 hover:bg-ink-50 dark:border-ink-800 dark:hover:bg-ink-950/40"
                        >
                          <td
                            className="max-w-md truncate px-4 py-2 font-mono text-xs text-ink-800 dark:text-ink-200"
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
                              <div className="space-y-1">
                                <div className="flex flex-wrap items-center gap-2">
                                  <StatusChip tone={ok ? 'success' : 'danger'}>
                                    {w.last_status_code
                                      ? t('webhooks.httpStatus', { code: w.last_status_code })
                                      : t('webhooks.noAnswer')}
                                  </StatusChip>
                                  <span className="text-ink-500">{formatDateTime(w.last_fired_at)}</span>
                                </div>
                                {why && !ok ? (
                                  <p
                                    className="max-w-xs break-words text-danger-700 dark:text-danger-400"
                                    title={w.last_error ?? undefined}
                                  >
                                    {why}
                                  </p>
                                ) : null}
                              </div>
                            ) : (
                              <span className="text-ink-500 dark:text-ink-400">{t('webhooks.never')}</span>
                            )}
                          </td>
                          <td className="px-4 py-2 text-center">
                            <input
                              type="checkbox"
                              aria-label={t('webhooks.toggleAria', { url: w.url })}
                              checked={w.enabled}
                              disabled={patch.isPending || !canManage}
                              onChange={(e) => patch.mutate({ w, enabled: e.target.checked })}
                            />
                          </td>
                          {canManage ? (
                            <td className="px-4 py-2 text-right text-xs">
                              <button
                                type="button"
                                className="text-accent-600 hover:underline disabled:opacity-50"
                                aria-label={t('webhooks.testAria', { url: w.url })}
                                disabled={test.isPending}
                                onClick={() => test.mutate(w)}
                              >
                                {test.isPending && test.variables?.id === w.id
                                  ? t('webhooks.testing')
                                  : t('webhooks.test')}
                              </button>
                              <span className="mx-1 text-ink-300">·</span>
                              <button
                                type="button"
                                className="text-danger-700 hover:underline dark:text-danger-400"
                                aria-label={t('webhooks.deleteAria', { url: w.url })}
                                onClick={() => {
                                  remove.reset();
                                  setDeleting(w);
                                }}
                              >
                                {t('actions.delete', { ns: 'common' })}
                              </button>
                            </td>
                          ) : null}
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          )}
          <Pagination
            page={clampPage(page, items.length)}
            total={items.length}
            onPage={setPage}
            className="mt-3"
          />
        </section>
      </div>

      <ConfirmDeleteDialog
        open={deleting !== null}
        title={t('webhooks.deleteTitle')}
        body={deleting ? t('webhooks.deleteConfirm', { url: deleting.url }) : null}
        confirmLabel={t('actions.delete', { ns: 'common' })}
        pendingLabel={t('webhooks.deleting')}
        pending={remove.isPending}
        error={remove.error}
        onConfirm={() => deleting && remove.mutate(deleting)}
        onClose={() => setDeleting(null)}
      />
    </div>
  );
}

function NewWebhookForm({
  workspaceId,
  existingUrls,
  onCreated,
}: {
  workspaceId: string;
  existingUrls: string[];
  onCreated: (message: string) => void;
}) {
  const qc = useQueryClient();
  const { t } = useTranslation('automation');
  const [url, setUrl] = useState('');
  const [secret, setSecret] = useState('');
  const [selected, setSelected] = useState<Set<string>>(new Set(['run.succeeded', 'drift.alert']));

  const create = useMutation({
    mutationFn: () =>
      webhooksApi.create(workspaceId, {
        url: url.trim(),
        event_types: Array.from(selected),
        secret: secret || undefined,
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['workspaces', workspaceId, 'webhooks'] });
      onCreated(t('webhooks.notice.created', { url: url.trim() }));
      setUrl('');
      setSecret('');
    },
  });

  const urlInvalid = url.trim() !== '' && !isHttpUrl(url);
  const normalizedUrl = url.trim().replace(/\/+$/, '').toLowerCase();
  const urlDuplicate =
    !urlInvalid && normalizedUrl !== '' && existingUrls.some((u) => u.trim().replace(/\/+$/, '').toLowerCase() === normalizedUrl);
  const secretShort = secret.length > 0 && secret.length < 8;

  return (
    <section className="card">
      <h2 className="mb-3 text-sm font-medium text-ink-900 dark:text-ink-50">{t('webhooks.newTitle')}</h2>
      <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
        <div>
          <div className="flex items-center gap-1">
            <label className="field" htmlFor="url">
            {t('webhooks.urlLabel')}
          </label>
            <HelpTip id="deploy.webhook" />
          </div>
          <input
            id="url"
            className="input"
            type="url"
            inputMode="url"
            autoComplete="off"
            placeholder={t('webhooks.urlPlaceholder')}
            aria-invalid={urlInvalid}
            aria-describedby={urlInvalid ? 'url-error' : undefined}
            value={url}
            onChange={(e) => setUrl(e.target.value)}
          />
          {urlInvalid ? (
            <p id="url-error" className="error mt-1">
              {t('webhooks.urlInvalid')}
            </p>
          ) : null}
          {urlDuplicate ? (
            <p id="url-duplicate" role="alert" className="error mt-1">
              {t('webhooks.urlDuplicate')}
            </p>
          ) : null}
        </div>
        <div>
          <div className="mb-1 flex items-center gap-1">
<label className="field" htmlFor="secret">{t('webhooks.secretLabel')}</label>
<HelpTip id="deploy.webhookSecret" />
</div>
          {/* "new-password" is what stops browsers filling in the saved login. */}
          <input
            id="secret"
            className="input"
            type="password"
            autoComplete="new-password"
            value={secret}
            aria-invalid={secretShort}
            aria-describedby={secretShort ? 'secret-error' : undefined}
            onChange={(e) => setSecret(e.target.value)}
            placeholder={t('webhooks.secretPlaceholder')}
          />
          {secretShort ? (
            <p id="secret-error" className="error mt-1">
              {t('webhooks.secretShort')}
            </p>
          ) : null}
        </div>
        <div className="md:col-span-2">
          <div className="field mb-2">{t('webhooks.eventTypesLabel')}</div>
          <div className="grid grid-cols-[repeat(auto-fill,minmax(11rem,1fr))] gap-x-3 gap-y-1.5">
            {EVENT_TYPES.map((e) => {
              const checked = selected.has(e);
              return (
                <label key={e} className="flex cursor-pointer items-center gap-2 text-xs">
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
      <div className="mt-3 flex flex-wrap items-center gap-3">
        <button
          className="btn-primary"
          disabled={!isHttpUrl(url) || urlDuplicate || selected.size === 0 || secretShort || create.isPending}
          onClick={() => create.mutate()}
        >
          {create.isPending ? t('webhooks.submitting') : t('webhooks.submit')}
        </button>
        {create.error && <ErrorBanner error={create.error} />}
      </div>
    </section>
  );
}
