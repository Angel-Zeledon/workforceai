/**
 * Wizard of a scheduled prediction: data -> when -> list -> delivery -> review.
 *
 * The review step runs the real thing on the data now (a dry run, nothing is
 * saved or sent) and shows the first 20 rows, so people see the list before
 * the first Monday. The same dry run in the "list" step fills the column
 * pickers, because the columns of the scored table (including the
 * `probability_<class>` ones) are only known once the model has scored.
 */

import { useEffect, useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import { CircleAlert, Loader2, Play } from 'lucide-react';
import { dataSourcesApi, predSchedulesApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import type { PredLink, PredPreview, PredSchedule } from '@/api/types';
import { Dialog } from '@/components/Dialog';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { Button } from '@/components/ui/Button';
import { Select } from '@/components/ui/Select';
import { Switch } from '@/components/ui/Switch';
import { formatInteger, intlLocale } from '@/i18n/format';
import {
  CONTROL_PCT_MAX,
  HOURS,
  VALUELESS_OPS,
  WIZARD_STEPS,
  buildInput,
  buildOutput,
  clock,
  draftFromSchedule,
  emptyDraft,
  orderColumns,
  stepIssue,
  weekdayLabel,
  zoneChoices,
  type Draft,
  type WizardStep,
} from './predSchedule.helpers';
import { describeTimetable } from './describe';

const FIELD =
  'w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100';
const LABEL = 'mb-1 block text-[12px] font-medium text-ink-600 dark:text-ink-300';
const OPS = ['>', '>=', '<', '<=', '==', '!=', 'contains', 'is_empty', 'not_empty'] as const;

export interface PredScheduleWizardProps {
  open: boolean;
  onClose: () => void;
  workspaceId: string;
  deploymentId: string;
  /** Control group a new schedule starts with (10 for retention cases); the user may set 0. */
  defaultControlPct?: number;
  /** Editing when set. */
  schedule?: PredSchedule | null;
  /** Called after saving; `link` is set when a private link was just made (shown once). */
  onSaved: (s: PredSchedule, link: PredLink | null) => void;
}

export function PredScheduleWizard(props: PredScheduleWizardProps) {
  const { open, onClose, workspaceId, deploymentId, schedule, onSaved } = props;
  const suggestedPct = props.defaultControlPct ?? 0;
  const { t } = useTranslation('deploy');
  const qc = useQueryClient();
  const [step, setStep] = useState<WizardStep>('data');
  const [draft, setDraft] = useState<Draft>(() => emptyDraft());
  const [preview, setPreview] = useState<PredPreview | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const set = <K extends keyof Draft>(key: K, value: Draft[K]) => {
    setDraft((d) => ({ ...d, [key]: value }));
    if (key !== 'name' && key !== 'emailOn' && key !== 'userIds' && key !== 'webhookOn') {
      setPreview(null);
    }
  };

  useEffect(() => {
    if (!open) return;
    setStep('data');
    setDraft(
      schedule
        ? draftFromSchedule(schedule)
        : { ...emptyDraft(), controlPct: suggestedPct > 0 ? String(suggestedPct) : '' },
    );
    setPreview(null);
    setPreviewError(null);
    setSaveError(null);
  }, [open, schedule, suggestedPct]);

  const sources = useQuery({
    queryKey: ['data-sources', workspaceId],
    queryFn: () => dataSourcesApi.list(workspaceId),
    enabled: open,
  });
  const recipients = useQuery({
    queryKey: ['pred-recipients', workspaceId],
    queryFn: () => predSchedulesApi.recipients(workspaceId),
    enabled: open,
  });

  const runPreview = useMutation({
    mutationFn: () =>
      predSchedulesApi.preview(deploymentId, {
        data_source_id: draft.dataSourceId,
        output: buildOutput(draft),
      }),
    onMutate: () => setPreviewError(null),
    onSuccess: setPreview,
    onError: (e) => {
      setPreview(null);
      setPreviewError(errorMessage(e));
    },
  });

  const save = useMutation({
    mutationFn: async () => {
      const body = buildInput(draft);
      const saved = schedule
        ? await predSchedulesApi.patch(schedule.id, body)
        : await predSchedulesApi.create(deploymentId, body);
      let link: PredLink | null = null;
      if (draft.linkOn && !saved.link.enabled) link = await predSchedulesApi.createLink(saved.id);
      if (!draft.linkOn && saved.link.enabled) await predSchedulesApi.revokeLink(saved.id);
      return { saved, link };
    },
    onMutate: () => setSaveError(null),
    onSuccess: ({ saved, link }) => {
      void qc.invalidateQueries({ queryKey: ['pred-schedules'] });
      onSaved(saved, link);
    },
    onError: (e) => setSaveError(errorMessage(e)),
  });

  const idx = WIZARD_STEPS.indexOf(step);
  const issue = stepIssue(step, draft);
  const columns = useMemo(() => orderColumns(preview?.columns ?? []), [preview]);
  const locale = intlLocale();

  const issueText = (i: ReturnType<typeof stepIssue>): string | null => {
    switch (i) {
      case 'name':
        return t('predSchedule.wizard.name');
      case 'source':
        return t('predSchedule.wizard.sourcePlaceholder');
      case 'cron':
        return t('predSchedule.wizard.cronHint');
      case 'filterValue':
        return t('predSchedule.wizard.filterOn');
      case 'recipients':
        return t('predSchedule.wizard.emailHint');
      default:
        return null;
    }
  };

  const footer = (
    <div className="flex w-full flex-wrap items-center justify-between gap-2">
      <Button variant="ghost" onClick={onClose}>
        {t('predSchedule.wizard.cancel')}
      </Button>
      <div className="flex items-center gap-2">
        {idx > 0 && (
          <Button onClick={() => setStep(WIZARD_STEPS[idx - 1])}>{t('predSchedule.wizard.back')}</Button>
        )}
        {step !== 'review' ? (
          <Button
            variant="primary"
            disabled={issue !== null}
            title={issue ? (issueText(issue) ?? undefined) : undefined}
            onClick={() => setStep(WIZARD_STEPS[idx + 1])}
          >
            {t('predSchedule.wizard.next')}
          </Button>
        ) : (
          <Button variant="primary" disabled={save.isPending} onClick={() => save.mutate()}>
            {save.isPending
              ? t('predSchedule.wizard.saving')
              : schedule
                ? t('predSchedule.wizard.save')
                : t('predSchedule.wizard.create')}
          </Button>
        )}
      </div>
    </div>
  );

  return (
    <Dialog
      open={open}
      onClose={onClose}
      size="lg"
      title={schedule ? t('predSchedule.wizard.titleEdit') : t('predSchedule.wizard.titleNew')}
      footer={footer}
    >
      <ol aria-label={t('predSchedule.wizard.stepsAria')} className="mb-4 flex flex-wrap gap-1.5 text-[12px]">
        {WIZARD_STEPS.map((s, i) => (
          <li
            key={s}
            aria-current={s === step ? 'step' : undefined}
            className={`rounded-full border px-2.5 py-0.5 ${
              s === step
                ? 'border-accent-500 bg-accent-50 text-accent-700 dark:bg-accent-950 dark:text-accent-300'
                : i < idx
                  ? 'border-ink-200 text-ink-700 dark:border-ink-700 dark:text-ink-200'
                  : 'border-ink-200 text-ink-400 dark:border-ink-800'
            }`}
          >
            {i + 1}. {t(`predSchedule.wizard.steps.${s}`)}
          </li>
        ))}
      </ol>

      {step === 'data' && (
        <div className="space-y-4">
          <div>
            <div className="flex items-center gap-1">
              <label htmlFor="ps-name" className={LABEL}>
              {t('predSchedule.wizard.name')}
            </label>
              <HelpTip id="deploy.schName" />
            </div>
            <input
              id="ps-name"
              className={FIELD}
              maxLength={120}
              value={draft.name}
              placeholder={t('predSchedule.wizard.namePlaceholder')}
              onChange={(e) => set('name', e.target.value)}
            />
          </div>
          <div>
            <div className="flex items-center gap-1">
              <label htmlFor="ps-source" className={LABEL}>
              {t('predSchedule.wizard.source')}
            </label>
              <HelpTip id="deploy.schSource" />
            </div>
            {sources.data && sources.data.length === 0 ? (
              <p className="text-[13px] text-ink-500">{t('predSchedule.wizard.noSources')}</p>
            ) : (
              <Select
                id="ps-source"
                value={draft.dataSourceId}
                onChange={(v) => set('dataSourceId', v)}
                options={[
                  { value: '', label: t('predSchedule.wizard.sourcePlaceholder') },
                  ...(sources.data ?? []).map((d) => ({ value: d.id, label: d.name })),
                ]}
              />
            )}
            <p className="mt-1 text-[12px] text-ink-500 dark:text-ink-400">
              {t('predSchedule.wizard.sourceHint')}
            </p>
          </div>
        </div>
      )}

      {step === 'when' && (
        <div className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <div className="flex items-center gap-1">
                <label htmlFor="ps-freq" className={LABEL}>
                {t('predSchedule.wizard.frequency')}
              </label>
                <HelpTip id="deploy.schFrequency" />
              </div>
              <Select
                id="ps-freq"
                value={draft.frequency}
                onChange={(v) => set('frequency', v as Draft['frequency'])}
                options={(['daily', 'weekly', 'monthly', 'cron'] as const).map((f) => ({
                  value: f,
                  label: t(`predSchedule.wizard.${f}`),
                }))}
              />
            </div>
            {draft.frequency === 'weekly' && (
              <div>
                <div className="flex items-center gap-1">
                  <label htmlFor="ps-weekday" className={LABEL}>
                  {t('predSchedule.wizard.weekday')}
                </label>
                  <HelpTip id="deploy.schWeekday" />
                </div>
                <Select
                  id="ps-weekday"
                  value={String(draft.weekday)}
                  onChange={(v) => set('weekday', Number(v))}
                  options={[0, 1, 2, 3, 4, 5, 6].map((d) => ({
                    value: String(d),
                    label: weekdayLabel(d, locale),
                  }))}
                />
              </div>
            )}
            {draft.frequency === 'monthly' && (
              <div>
                <div className="flex items-center gap-1">
                  <label htmlFor="ps-day" className={LABEL}>
                  {t('predSchedule.wizard.dayOfMonth')}
                </label>
                  <HelpTip id="deploy.schDayOfMonth" />
                </div>
                <Select
                  id="ps-day"
                  value={String(draft.day)}
                  onChange={(v) => set('day', Number(v))}
                  options={Array.from({ length: 28 }, (_, i) => ({
                    value: String(i + 1),
                    label: String(i + 1),
                  }))}
                />
                <p className="mt-1 text-[12px] text-ink-500">{t('predSchedule.wizard.dayHint')}</p>
              </div>
            )}
            {draft.frequency !== 'cron' && (
              <div>
                <div className="flex items-center gap-1">
                  <label htmlFor="ps-hour" className={LABEL}>
                  {t('predSchedule.wizard.hour')}
                </label>
                  <HelpTip id="deploy.schHour" />
                </div>
                <Select
                  id="ps-hour"
                  value={String(draft.hour)}
                  onChange={(v) => set('hour', Number(v))}
                  options={HOURS.map((h) => ({ value: String(h), label: clock(h, 0) }))}
                />
              </div>
            )}
          </div>
          {draft.frequency === 'cron' && (
            <div>
              <span className="inline-flex items-center gap-1"><label htmlFor="ps-cron" className={LABEL}>
                {t('predSchedule.wizard.cronLabel')}</label><HelpTip id="deploy.predCron" /></span>
              <input
                id="ps-cron"
                className={`${FIELD} font-mono`}
                value={draft.cron}
                onChange={(e) => set('cron', e.target.value)}
              />
              <p className="mt-1 text-[12px] text-ink-500">{t('predSchedule.wizard.cronHint')}</p>
            </div>
          )}
          <div>
            <span className="inline-flex items-center gap-1"><label htmlFor="ps-zone" className={LABEL}>
              {t('predSchedule.wizard.zone')}</label><HelpTip id="deploy.predTimezone" /></span>
            <Select
              id="ps-zone"
              value={draft.timezone}
              onChange={(v) => set('timezone', v)}
              options={zoneChoices(draft.timezone).map((z) => ({ value: z, label: z }))}
            />
          </div>
          <p className="text-[13px] font-medium text-ink-800 dark:text-ink-100">
            {describeTimetable(t, locale, buildInput(draft).timetable, draft.timezone)}
          </p>
        </div>
      )}

      {step === 'filter' && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-2">
            <Button
              icon={runPreview.isPending ? Loader2 : Play}
              disabled={!draft.dataSourceId || runPreview.isPending}
              onClick={() => runPreview.mutate()}
            >
              {runPreview.isPending ? t('predSchedule.wizard.testing') : t('predSchedule.wizard.testData')}
            </Button>
            {!preview && !previewError && (
              <span className="text-[12px] text-ink-500">{t('predSchedule.wizard.testFirst')}</span>
            )}
            {preview && (
              <span className="text-[12px] text-ink-600 dark:text-ink-300">
                {t('predSchedule.wizard.counts', {
                  rows: formatInteger(preview.rows_in),
                  matched: formatInteger(preview.rows_matched),
                  out: formatInteger(preview.rows_out),
                })}
              </span>
            )}
          </div>
          {previewError && <ErrorLine text={previewError} />}

          <div className="rounded-lg border border-ink-200 p-3 dark:border-ink-800">
            <span className="inline-flex items-center gap-1"><label className="flex items-center gap-2 text-[13px] font-medium text-ink-800 dark:text-ink-100">
              <Switch
                checked={draft.filterOn}
                onChange={(v) => set('filterOn', v)}
                aria-label={t('predSchedule.wizard.filterOn')}
              />
              {t('predSchedule.wizard.filterOn')}</label><HelpTip id="deploy.predFilter" /></span>
            <p className="mt-1 text-[12px] text-ink-500">{t('predSchedule.wizard.filterHelp')}</p>
            {draft.filterOn && (
              <div className="mt-3 grid gap-3 sm:grid-cols-3">
                <ColumnField
                  id="ps-fcol"
                  label={t('predSchedule.wizard.column')}
                  value={draft.filterColumn}
                  columns={columns}
                  onChange={(v) => set('filterColumn', v)}
                />
                <div>
                  <div className="flex items-center gap-1">
                    <label htmlFor="ps-fop" className={LABEL}>
                    {t('predSchedule.wizard.operator')}
                  </label>
                    <HelpTip id="deploy.predFilter" />
                  </div>
                  <Select
                    id="ps-fop"
                    value={draft.filterOp}
                    onChange={(v) => set('filterOp', v as Draft['filterOp'])}
                    options={OPS.map((o) => ({ value: o, label: t(`predSchedule.wizard.ops.${o}`) }))}
                  />
                </div>
                {!VALUELESS_OPS.has(draft.filterOp) && (
                  <div>
                    <div className="flex items-center gap-1">
                      <label htmlFor="ps-fval" className={LABEL}>
                      {t('predSchedule.wizard.value')}
                    </label>
                      <HelpTip id="deploy.predFilter" />
                    </div>
                    <input
                      id="ps-fval"
                      className={FIELD}
                      value={draft.filterValue}
                      placeholder={t('predSchedule.wizard.valuePlaceholder')}
                      onChange={(e) => set('filterValue', e.target.value)}
                    />
                  </div>
                )}
              </div>
            )}
          </div>

          <div className="grid gap-3 sm:grid-cols-3">
            <ColumnField
              id="ps-sort"
              label={t('predSchedule.wizard.sortBy')}
              value={draft.sortColumn}
              columns={columns}
              emptyLabel={t('predSchedule.wizard.noSort')}
              onChange={(v) => set('sortColumn', v)}
            />
            {draft.sortColumn && (
              <div>
                <label htmlFor="ps-dir" className={LABEL}>
                  &nbsp;
                </label>
                <Select
                  id="ps-dir"
                  value={draft.sortDescending ? 'desc' : 'asc'}
                  onChange={(v) => set('sortDescending', v === 'desc')}
                  options={[
                    { value: 'desc', label: t('predSchedule.wizard.highFirst') },
                    { value: 'asc', label: t('predSchedule.wizard.lowFirst') },
                  ]}
                />
              </div>
            )}
            <div>
              <div className="flex items-center gap-1">
                <label htmlFor="ps-top" className={LABEL}>
                {t('predSchedule.wizard.topN')}
              </label>
                <HelpTip id="deploy.predFilter" />
              </div>
              <div className="flex items-center gap-2">
                <input
                  id="ps-top"
                  className={FIELD}
                  inputMode="numeric"
                  value={draft.topN}
                  onChange={(e) => set('topN', e.target.value.replace(/[^0-9]/g, ''))}
                />
                <span className="text-[12px] text-ink-500">{t('predSchedule.wizard.topNUnit')}</span>
              </div>
              <p className="mt-1 text-[12px] text-ink-500">{t('predSchedule.wizard.topNHint')}</p>
            </div>
          </div>

          <ColumnField
            id="ps-id"
            label={t('predSchedule.wizard.idColumn')}
            value={draft.idColumn}
            columns={columns}
            emptyLabel={t('predSchedule.wizard.noId')}
            hint={t('predSchedule.wizard.idColumnHint')}
            onChange={(v) => set('idColumn', v)}
          />

          <div>
            <span className="inline-flex items-center gap-1"><label htmlFor="ps-control" className={LABEL}>
              {t('predSchedule.wizard.controlPct')}</label><HelpTip id="deploy.controlGroup" /></span>
            <div className="flex items-center gap-2">
              <input
                id="ps-control"
                className={FIELD}
                inputMode="numeric"
                value={draft.controlPct}
                onChange={(e) => {
                  const v = e.target.value.replace(/[^0-9]/g, '').slice(0, 2);
                  set('controlPct', v && Number(v) > CONTROL_PCT_MAX ? String(CONTROL_PCT_MAX) : v);
                }}
              />
              <span className="text-[12px] text-ink-500">%</span>
            </div>
            <p className="mt-1 text-[12px] text-ink-500">
              {suggestedPct > 0
                ? t('predSchedule.wizard.controlPctRetention', { pct: suggestedPct })
                : t('predSchedule.wizard.controlPctHint')}
            </p>
          </div>

          <fieldset>
            <legend className={LABEL}>{t('predSchedule.wizard.columns')}</legend>
            {columns.length === 0 ? (
              <p className="text-[12px] text-ink-500">{t('predSchedule.wizard.columnsAll')}</p>
            ) : (
              <div className="flex max-h-32 flex-wrap gap-1.5 overflow-y-auto">
                {columns.map((c) => {
                  const on = draft.columns.includes(c);
                  return (
                    <button
                      key={c}
                      type="button"
                      aria-pressed={on}
                      onClick={() =>
                        set('columns', on ? draft.columns.filter((x) => x !== c) : [...draft.columns, c])
                      }
                      className={`rounded-full border px-2.5 py-0.5 font-mono text-[12px] ${
                        on
                          ? 'border-accent-500 bg-accent-50 text-accent-700 dark:bg-accent-950 dark:text-accent-300'
                          : 'border-ink-200 text-ink-600 dark:border-ink-700 dark:text-ink-300'
                      }`}
                    >
                      {c}
                    </button>
                  );
                })}
              </div>
            )}
            <p className="mt-1 text-[12px] text-ink-500">{t('predSchedule.wizard.columnsHint')}</p>
          </fieldset>
        </div>
      )}

      {step === 'delivery' && (
        <div className="space-y-4">
          <div className="rounded-lg border border-ink-200 p-3 dark:border-ink-800">
            <div className="flex items-center gap-1">
              <label className="flex items-center gap-2 text-[13px] font-medium text-ink-800 dark:text-ink-100">
              <Switch
                checked={draft.emailOn}
                onChange={(v) => set('emailOn', v)}
                aria-label={t('predSchedule.wizard.emailOn')}
              />
              {t('predSchedule.wizard.emailOn')}
            </label>
              <HelpTip id="deploy.schEmail" />
            </div>
            <p className="mt-1 text-[12px] text-ink-500">{t('predSchedule.wizard.emailHint')}</p>
            {draft.emailOn &&
              (recipients.data && recipients.data.items.length === 0 ? (
                <p className="mt-2 text-[12px] text-ink-500">{t('predSchedule.wizard.noRecipients')}</p>
              ) : (
                <div className="mt-2 space-y-1">
                  {(recipients.data?.items ?? []).map((r) => (
                    <label key={r.id} className="flex items-center gap-2 text-[13px]">
                      <input
                        type="checkbox"
                        checked={draft.userIds.includes(r.id)}
                        onChange={(e) =>
                          set(
                            'userIds',
                            e.target.checked
                              ? [...draft.userIds, r.id]
                              : draft.userIds.filter((x) => x !== r.id),
                          )
                        }
                      />
                      <span>{r.name ? `${r.name} (${r.email})` : r.email}</span>
                    </label>
                  ))}
                  {recipients.data && (
                    <p className="text-[12px] text-ink-500">
                      {t('predSchedule.wizard.recipientsMax', { max: recipients.data.max })}
                    </p>
                  )}
                </div>
              ))}
          </div>
          <div className="rounded-lg border border-ink-200 p-3 dark:border-ink-800">
            <span className="inline-flex items-center gap-1"><label className="flex items-center gap-2 text-[13px] font-medium text-ink-800 dark:text-ink-100">
              <Switch
                checked={draft.linkOn}
                onChange={(v) => set('linkOn', v)}
                aria-label={t('predSchedule.wizard.linkOn')}
              />
              {t('predSchedule.wizard.linkOn')}</label><HelpTip id="deploy.predLink" /></span>
            <p className="mt-1 text-[12px] text-ink-500">{t('predSchedule.wizard.linkHint')}</p>
          </div>
          <div className="rounded-lg border border-ink-200 p-3 dark:border-ink-800">
            <div className="flex items-center gap-1">
              <label className="flex items-center gap-2 text-[13px] font-medium text-ink-800 dark:text-ink-100">
              <Switch
                checked={draft.webhookOn}
                onChange={(v) => set('webhookOn', v)}
                aria-label={t('predSchedule.wizard.webhookOn')}
              />
              {t('predSchedule.wizard.webhookOn')}
            </label>
              <HelpTip id="deploy.webhook" />
            </div>
            <p className="mt-1 text-[12px] text-ink-500">{t('predSchedule.wizard.webhookHint')}</p>
          </div>
        </div>
      )}

      {step === 'review' && (
        <div className="space-y-4">
          <dl className="grid gap-x-4 gap-y-2 text-[13px] sm:grid-cols-[8rem_1fr]">
            <dt className="text-ink-500">{t('predSchedule.wizard.name')}</dt>
            <dd className="font-medium">{draft.name}</dd>
            <dt className="text-ink-500">{t('predSchedule.wizard.summaryData')}</dt>
            <dd>{sources.data?.find((s) => s.id === draft.dataSourceId)?.name ?? '-'}</dd>
            <dt className="text-ink-500">{t('predSchedule.wizard.summaryWhen')}</dt>
            <dd>{describeTimetable(t, locale, buildInput(draft).timetable, draft.timezone)}</dd>
            <dt className="text-ink-500">{t('predSchedule.wizard.summaryFilter')}</dt>
            <dd>{filterSummary(t, draft)}</dd>
            <dt className="text-ink-500">{t('predSchedule.wizard.summaryDelivery')}</dt>
            <dd>{deliverySummary(t, draft)}</dd>
          </dl>
          <div>
            <div className="mb-2 flex flex-wrap items-center gap-2">
              <h3 className="text-[13px] font-semibold">{t('predSchedule.wizard.reviewPreview')}</h3>
              <HelpTip id="deploy.predSchedule" />
              <Button
                icon={runPreview.isPending ? Loader2 : Play}
                disabled={runPreview.isPending}
                onClick={() => runPreview.mutate()}
              >
                {preview ? t('predSchedule.wizard.reviewRefresh') : t('predSchedule.wizard.reviewLoad')}
              </Button>
            </div>
            {previewError && <ErrorLine text={previewError} />}
            {preview && (
              <>
                <p className="mb-1 text-[12px] text-ink-600 dark:text-ink-300">
                  {t('predSchedule.wizard.counts', {
                    rows: formatInteger(preview.rows_in),
                    matched: formatInteger(preview.rows_matched),
                    out: formatInteger(preview.rows_out),
                  })}
                  {preview.sampled ? ` - ${t('predSchedule.wizard.reviewSampled')}` : ''}
                </p>
                <PreviewTable preview={preview} empty={t('predSchedule.wizard.reviewNone')} />
              </>
            )}
          </div>
          {saveError && <ErrorLine text={saveError} />}
        </div>
      )}
    </Dialog>
  );
}

function ErrorLine({ text }: { text: string }) {
  return (
    <p role="alert" className="flex items-start gap-1.5 text-[13px] text-danger-700 dark:text-danger-500">
      <CircleAlert className="mt-0.5 h-4 w-4 shrink-0" />
      <span>{text}</span>
    </p>
  );
}

/** A picker of the known columns, or a free text box until the data was tried. */
function ColumnField(props: {
  id: string;
  label: string;
  value: string;
  columns: string[];
  onChange: (v: string) => void;
  emptyLabel?: string;
  hint?: string;
}) {
  const { id, label, value, columns, onChange, emptyLabel, hint } = props;
  const known = columns.length > 0;
  return (
    <div>
      <label htmlFor={id} className={LABEL}>
        {label}
      </label>
      {known ? (
        <Select
          id={id}
          value={value}
          onChange={onChange}
          options={[
            { value: '', label: emptyLabel ?? '' },
            ...columns.map((c) => ({ value: c, label: c })),
          ]}
        />
      ) : (
        <input
          id={id}
          className={`${FIELD} font-mono`}
          value={value}
          placeholder="probability_1"
          onChange={(e) => onChange(e.target.value)}
        />
      )}
      {hint && <p className="mt-1 text-[12px] text-ink-500">{hint}</p>}
    </div>
  );
}

function PreviewTable({ preview, empty }: { preview: PredPreview; empty: string }) {
  if (preview.rows.length === 0) return <p className="text-[13px] text-ink-500">{empty}</p>;
  const cols = preview.out_columns.slice(0, 12);
  return (
    <div className="max-h-64 overflow-auto rounded-lg border border-ink-200 dark:border-ink-800">
      <table className="w-full text-left text-[12px]">
        <thead className="sticky top-0 bg-ink-50 dark:bg-ink-900">
          <tr>
            {cols.map((c) => (
              <th key={c} className="whitespace-nowrap px-2 py-1 font-mono font-medium">
                {c}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {preview.rows.map((r, i) => (
            <tr key={i} className="border-t border-ink-100 dark:border-ink-800">
              {cols.map((c) => (
                <td key={c} className="whitespace-nowrap px-2 py-1 tabular-nums">
                  {r[c] === null || r[c] === undefined ? '' : String(r[c])}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

type T = TFunction<'deploy'>;

function filterSummary(t: T, d: Draft): string {
  const parts: string[] = [];
  if (d.filterOn && d.filterColumn) {
    parts.push(
      t('predSchedule.wizard.filterText', {
        column: d.filterColumn,
        op: t(`predSchedule.wizard.ops.${d.filterOp}`),
        value: VALUELESS_OPS.has(d.filterOp) ? '' : d.filterValue,
      }).trim(),
    );
  }
  const n = Number.parseInt(d.topN, 10);
  if (n > 0) parts.push(t('predSchedule.wizard.topText', { n }));
  return parts.length ? parts.join(', ') : t('predSchedule.wizard.everyRow');
}

function deliverySummary(t: T, d: Draft): string {
  const parts: string[] = [];
  if (d.emailOn && d.userIds.length) {
    parts.push(t('predSchedule.wizard.deliveryEmail', { count: d.userIds.length }));
  }
  if (d.linkOn) parts.push(t('predSchedule.wizard.deliveryLink'));
  if (d.webhookOn) parts.push(t('predSchedule.wizard.deliveryWebhook'));
  return parts.length ? parts.join(', ') : t('predSchedule.wizard.deliveryNone');
}
