/**
 * "Publish predictions as a table": keep the batch, scheduled and sampled online predictions of a
 * deployment as a data source (SQL editor, dashboards, reports, Ask your data), see the daily model
 * health, and write the rows back to a table in the customer's own database.
 */
import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { LayoutDashboard, RefreshCw, Table2, X } from 'lucide-react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { predSinkApi } from '@/api/endpoints';
import { PRED_SINK_MAX_EXTRA_COLUMNS, PRED_SINK_SOURCES, type PredSinkOn } from '@/api/predSinkTypes';
import { HelpLabel } from '@/components/deploy/HelpLabel';
import { ModelHealthCard } from '@/components/deploy/ModelHealthCard';
import { PredictionDestinations } from '@/components/deploy/PredictionDestinations';
import {
  addExtra,
  emptySinkForm,
  formToBody,
  sinkProblem,
  sinkToForm,
  type SinkForm,
} from '@/components/deploy/predSink.helpers';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { Switch } from '@/components/ui/Switch';
import { formatDateTime, formatInteger } from '@/i18n/format';

const INPUT =
  'w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100';

export const PRED_SINK_ANCHOR = 'prediction-sink';

export function PredictionSinkCard({
  deploymentId,
  workspaceId,
  canWrite,
  isAdmin = false,
}: {
  deploymentId: string;
  workspaceId: string;
  canWrite: boolean;
  isAdmin?: boolean;
}) {
  const { t, i18n } = useTranslation('predsink');
  const tx = t as unknown as (key: string, options?: Record<string, unknown>) => string;
  const qc = useQueryClient();
  const navigate = useNavigate();
  const key = ['pred-sink', deploymentId];
  const q = useQuery({ queryKey: key, queryFn: () => predSinkApi.get(deploymentId), retry: false });
  const [draft, setDraft] = useState<SinkForm | null>(null);
  const [extraInput, setExtraInput] = useState('');
  const [notice, setNotice] = useState<string | null>(null);

  const data = q.data;
  const on: PredSinkOn | null = data && data.configured ? data : null;
  const form: SinkForm = draft ?? (on ? sinkToForm(on) : emptySinkForm());
  const edit = (patch: Partial<SinkForm>) => setDraft({ ...form, ...patch });
  const maxRetention = data?.limits.max_pred_sink_retention_days ?? null;
  const problem = sinkProblem(form, maxRetention);

  const refresh = () => {
    setDraft(null);
    void qc.invalidateQueries({ queryKey: key });
    void qc.invalidateQueries({ queryKey: ['deployment-health', deploymentId] });
  };
  const save = useMutation({
    mutationFn: (body: ReturnType<typeof formToBody>) => predSinkApi.put(deploymentId, body),
    onSuccess: () => {
      setNotice(t('card.saved'));
      refresh();
    },
  });
  const sync = useMutation({
    mutationFn: () => predSinkApi.sync(deploymentId),
    onSuccess: () => {
      setNotice(t('card.synced'));
      refresh();
    },
  });
  const makeDashboard = useMutation({
    mutationFn: () => predSinkApi.dashboard(deploymentId, i18n.language.startsWith('es') ? 'es' : 'en'),
    onSuccess: (r) => navigate(`/workspaces/${workspaceId}/dashboards/${r.dashboard_id}`),
  });
  const error = save.error ?? sync.error ?? makeDashboard.error;
  const toggleSource = (s: (typeof PRED_SINK_SOURCES)[number]) =>
    edit({ sources: form.sources.includes(s) ? form.sources.filter((x) => x !== s) : [...form.sources, s] });

  return (
    <Card
      header={
        <>
          <Table2 className="h-4 w-4 text-ink-500" aria-hidden />
          <span id={PRED_SINK_ANCHOR}>
            <WithHelp id="deploy.predSink">{t('card.title')}</WithHelp>
          </span>
        </>
      }
    >
      <div className="space-y-4">
        <p className="max-w-3xl text-[13px] text-ink-600 dark:text-ink-300">{t('card.intro')}</p>
        {q.isError && (
          <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
            {errorMessage(q.error)}
          </p>
        )}
        {data && (
          <>
            {on && (
              <div className="flex items-center gap-2 text-[13px]">
                <span className="font-medium">{t('card.enable')}</span>
                <Switch
                  aria-label={t('card.enable')}
                  checked={on.enabled}
                  disabled={!canWrite || save.isPending}
                  onChange={(v) => save.mutate(formToBody({ ...sinkToForm(on), enabled: v }))}
                />
              </div>
            )}
            {!canWrite && <p className="text-[12px] text-ink-500">{t('card.readOnly')}</p>}

            <fieldset disabled={!canWrite} className="space-y-3">
              <legend className="flex items-center gap-1 text-[13px] font-medium">
                <span>{t('card.sources')}</span>
                <HelpTip id="deploy.predSinkSources" />
              </legend>
              <div className="flex flex-wrap gap-x-4 gap-y-1">
                {PRED_SINK_SOURCES.map((s) => (
                  <label key={s} className="flex items-center gap-1.5 text-[13px]">
                    <input type="checkbox" checked={form.sources.includes(s)} onChange={() => toggleSource(s)} />
                    {t(`sources.${s}`)}
                  </label>
                ))}
              </div>
              <div className="grid gap-3 sm:grid-cols-2">
                <HelpLabel help="deploy.predSinkIdColumn" label={<span className="text-[12.5px]">{t('card.idColumn')}</span>}>
                  <input
                    className={INPUT}
                    value={form.idColumn}
                    placeholder="customer_id"
                    onChange={(e) => edit({ idColumn: e.target.value })}
                  />
                </HelpLabel>
                <HelpLabel help="deploy.predSinkRetention" label={<span className="text-[12.5px]">{t('card.retention')}</span>}>
                  <input
                    className={INPUT}
                    inputMode="numeric"
                    value={form.retention}
                    placeholder={on ? String(on.effective_retention_days) : '90'}
                    onChange={(e) => edit({ retention: e.target.value })}
                  />
                </HelpLabel>
              </div>
              <div>
                <HelpLabel help="deploy.predSinkExtra" label={<span className="text-[12.5px]">{t('card.extra')}</span>}>
                  <div className="flex gap-2">
                    <input
                      className={INPUT}
                      value={extraInput}
                      placeholder="region"
                      onChange={(e) => setExtraInput(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') {
                          e.preventDefault();
                          edit({ extra: addExtra(form.extra, extraInput) });
                          setExtraInput('');
                        }
                      }}
                    />
                    <Button
                      disabled={!extraInput.trim() || form.extra.length >= PRED_SINK_MAX_EXTRA_COLUMNS}
                      onClick={() => {
                        edit({ extra: addExtra(form.extra, extraInput) });
                        setExtraInput('');
                      }}
                    >
                      {t('card.extraAdd')}
                    </Button>
                  </div>
                </HelpLabel>
                {form.extra.length > 0 && (
                  <ul className="mt-1.5 flex flex-wrap gap-1.5" aria-label={t('card.extra')}>
                    {form.extra.map((c) => (
                      <li key={c} className="flex items-center gap-1 rounded-full bg-ink-100 px-2 py-0.5 text-[12px] dark:bg-ink-800">
                        {c}
                        <button
                          type="button"
                          aria-label={t('card.extraRemove', { name: c })}
                          onClick={() => edit({ extra: form.extra.filter((x) => x !== c) })}
                        >
                          <X className="h-3 w-3" aria-hidden />
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
                <p className="mt-1 text-[12px] text-ink-500">{t('card.extraHint', { max: PRED_SINK_MAX_EXTRA_COLUMNS })}</p>
              </div>
            </fieldset>

            {problem && draft && (
              <p role="alert" className="text-[12.5px] text-danger-700 dark:text-danger-400">
                {tx(`problems.${problem}`, { max: maxRetention ?? '' })}
              </p>
            )}
            {canWrite && (
              <div className="flex flex-wrap gap-2">
                <Button
                  variant="primary"
                  disabled={problem !== null || save.isPending}
                  onClick={() => save.mutate(formToBody(form))}
                >
                  {on ? t('card.save') : t('card.publish')}
                </Button>
                {on && (
                  <Button icon={RefreshCw} disabled={sync.isPending} onClick={() => sync.mutate()}>
                    {t('card.sync')}
                  </Button>
                )}
              </div>
            )}
            {notice && (
              <p role="status" className="text-[13px] text-success-700 dark:text-success-500">
                {notice}
              </p>
            )}
            {error && (
              <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
                {errorMessage(error)}
              </p>
            )}

            {on && (
              <div className="space-y-2 rounded-lg border border-ink-100 p-3 text-[13px] dark:border-ink-800" data-testid="sink-status">
                <div className="flex items-center gap-1.5 font-medium">
                  <WithHelp id="deploy.predSinkTable">{t('status.table')}</WithHelp>
                  <code className="rounded bg-ink-100 px-1.5 py-0.5 text-[12px] dark:bg-ink-800">{on.table_name}</code>
                  {!on.enabled && <span className="text-ink-500">{t('status.off')}</span>}
                </div>
                <div className="flex items-center gap-1.5">
                  <WithHelp id="deploy.predSinkRows">{t('status.rows')}</WithHelp>
                  <span>{formatInteger(on.rows_total)}</span>
                  <span className="text-ink-500">
                    {on.rows_left_today === null
                      ? t('status.today', { rows: formatInteger(on.rows_today) })
                      : t('status.todayCap', {
                          rows: formatInteger(on.rows_today),
                          cap: formatInteger(on.rows_today + on.rows_left_today),
                        })}
                  </span>
                </div>
                <div className="text-ink-500">
                  {on.last_sync_at ? t('status.lastSync', { when: formatDateTime(on.last_sync_at) }) : t('status.never')}
                  {' · '}
                  {t('status.retention', { days: on.effective_retention_days })}
                </div>
                {on.last_error_code && (
                  <p role="alert" className="text-danger-700 dark:text-danger-400">
                    {t('status.lastError', { code: on.last_error_code })}
                  </p>
                )}
                <div className="flex flex-wrap gap-2 pt-1">
                  <Link className="text-accent-700 hover:underline dark:text-accent-400" to={`/workspaces/${workspaceId}/queries`}>
                    {t('card.openSql')}
                  </Link>
                  {on.data_source_id && (
                    <Link
                      className="text-accent-700 hover:underline dark:text-accent-400"
                      to={`/workspaces/${workspaceId}/datasets/${on.data_source_id}`}
                    >
                      {t('card.openDataset')}
                    </Link>
                  )}
                  {on.health_data_source_id && (
                    <Link
                      className="text-accent-700 hover:underline dark:text-accent-400"
                      to={`/workspaces/${workspaceId}/datasets/${on.health_data_source_id}`}
                    >
                      {t('card.openHealth')}
                    </Link>
                  )}
                  {canWrite && (
                    <Button icon={LayoutDashboard} disabled={makeDashboard.isPending} onClick={() => makeDashboard.mutate()}>
                      {t('card.makeDashboard')}
                    </Button>
                  )}
                </div>
              </div>
            )}

            {on && (
              <PredictionDestinations
                deploymentId={deploymentId}
                workspaceId={workspaceId}
                destinations={on.destinations}
                canWrite={canWrite}
                isAdmin={isAdmin}
                disabledByCap={
                  on.limits.max_pred_sink_destinations !== null &&
                  on.destinations.length >= on.limits.max_pred_sink_destinations
                }
              />
            )}
          </>
        )}
        {!data && !q.isError && <p className="text-[13px] text-ink-500">{t('loading')}</p>}
      </div>
    </Card>
  );
}

export function PredictionSinkPanel(props: {
  deploymentId: string;
  workspaceId: string;
  canWrite: boolean;
  isAdmin?: boolean;
}) {
  return (
    <div className="space-y-5">
      <PredictionSinkCard {...props} />
      <ModelHealthCard deploymentId={props.deploymentId} />
    </div>
  );
}

/** One line for batch and schedule screens: is this deployment's output published as a table? */
export function PredictionSinkHint({ deploymentId }: { deploymentId: string }) {
  const { t } = useTranslation('predsink');
  const q = useQuery({
    queryKey: ['pred-sink', deploymentId],
    queryFn: () => predSinkApi.get(deploymentId),
    retry: false,
  });
  if (!q.data) return null;
  const on = q.data.configured && q.data.enabled;
  return (
    <p className="text-[12.5px] text-ink-600 dark:text-ink-300" data-testid="sink-hint">
      <input type="checkbox" checked={on} readOnly aria-label={t('hint.label')} className="mr-1.5 align-middle" />
      {on && q.data.configured
        ? t('hint.on', { table: q.data.table_name })
        : t('hint.off')}{' '}
      <a className="text-accent-700 hover:underline dark:text-accent-400" href={`#${PRED_SINK_ANCHOR}`}>
        {t('hint.link')}
      </a>
    </p>
  );
}
