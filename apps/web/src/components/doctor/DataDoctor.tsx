/**
 * The data doctor: what is wrong with a dataset before training, in plain
 * words, with a proposed fix per finding. Nothing is applied on its own: a fix
 * runs when the person clicks it (`onFix`, in a pipeline) and a finding can be
 * ignored with a reason. Serious problems are shown first but never stop Train.
 */
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Check, ChevronDown, CircleAlert, CircleCheck, Info, Stethoscope, TriangleAlert, Undo2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { doctorApi, doctorKey, type DoctorFinding, type DoctorFix, type DoctorSeverity } from '@/api/doctor';
import { errorMessage } from '@/api/errors';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';
import { formatInteger } from '@/i18n/format';
import { findingText, fixLabel, HELP_FOR } from './doctorText';
import { isHandled, openCounts } from './doctorState';

/** The check of a dataset; shared by every place that shows it (one request, one cache entry). */
export function useDoctor(dataSourceId: string | null | undefined, target: string | null, task?: string | null) {
  return useQuery({
    queryKey: doctorKey(dataSourceId, target, task),
    queryFn: () => doctorApi.check(dataSourceId as string, target, task),
    enabled: !!dataSourceId,
    staleTime: 60_000,
    retry: false,
  });
}

export interface DataDoctorProps {
  dataSourceId: string | null | undefined;
  target: string | null;
  task?: string | null;
  /** Applies a fix to the open pipeline. Without it fixes are not offered (data source page). */
  onFix?: (fix: DoctorFix) => void;
  /** Whether a fix is already in the pipeline. */
  isApplied?: (fix: DoctorFix) => boolean;
  /** The person may look but not change the pipeline. */
  readOnly?: boolean;
  /** Train step: a one-line summary that opens the list. */
  compact?: boolean;
}

const STYLE: Record<DoctorSeverity, { Icon: typeof Info; tone: string }> = {
  blocker: { Icon: CircleAlert, tone: 'text-danger-700 dark:text-danger-300' },
  warning: { Icon: TriangleAlert, tone: 'text-warn-700 dark:text-warn-400' },
  info: { Icon: Info, tone: 'text-ink-600 dark:text-ink-300' },
};
const ORDER: DoctorSeverity[] = ['blocker', 'warning', 'info'];

export function DataDoctor({ dataSourceId, target, task, onFix, isApplied, readOnly, compact }: DataDoctorProps) {
  const { t } = useTranslation('data');
  const q = useDoctor(dataSourceId, target, task);
  const [manual, setManual] = useState<boolean | null>(null);
  const [showDismissed, setShowDismissed] = useState(false);
  if (!dataSourceId) return null;

  if (q.isPending) {
    return (
      <p role="status" className="text-[13px] text-ink-600 dark:text-ink-300">
        {t('doctor.checking')}
      </p>
    );
  }
  if (q.isError) {
    return (
      <div role="status" className="flex flex-wrap items-center gap-2 text-[13px] text-ink-600 dark:text-ink-300">
        <span>{t('doctor.failed', { reason: errorMessage(q.error) })}</span>
        <Button className="!py-1 !text-[12.5px]" onClick={() => void q.refetch()}>
          {t('doctor.retry')}
        </Button>
      </div>
    );
  }
  const report = q.data;
  const live = report.findings.filter((f) => !f.dismissed);
  const ignored = report.findings.filter((f) => f.dismissed);
  const counts = openCounts(report, isApplied);
  const blockers = counts.blocker;
  // The train step shows one line; serious problems open the list by themselves.
  const open = manual ?? (!compact || blockers > 0);

  if (report.findings.length === 0) {
    return (
      <p role="status" className="flex items-center gap-2 text-[13px] font-medium text-success-800 dark:text-success-300">
        <CircleCheck size={15} aria-hidden />
        {t('doctor.cleanRows', { count: report.rows })}
        <HelpTip id="data.doctor" />
      </p>
    );
  }

  const summary = ORDER.filter((s) => counts[s] > 0)
    .map((s) => t(`doctor.summary.${s}` as 'doctor.summary.blocker', { count: counts[s] }))
    .join(' · ');

  return (
    <section
      aria-label={t('doctor.title')}
      className="rounded-[12px] border border-[#ececef] bg-white dark:border-ink-800 dark:bg-ink-900"
    >
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-3">
        <Stethoscope size={16} aria-hidden className="shrink-0 text-accent-600 dark:text-accent-300" />
        <h3 className="flex items-center gap-1.5 text-[14px] font-semibold text-ink-900 dark:text-ink-50">
          {t('doctor.title')}
          <HelpTip id="data.doctor" />
        </h3>
        <p className={`min-w-0 flex-1 text-[13px] ${blockers > 0 ? STYLE.blocker.tone : 'text-ink-600 dark:text-ink-300'}`}>
          {summary || t('doctor.cleanRows', { count: report.rows })}
        </p>
        {compact && (
          <button
            type="button"
            aria-expanded={open}
            onClick={() => setManual(!open)}
            className="inline-flex items-center gap-1 text-[13px] font-medium text-accent-700 hover:underline dark:text-accent-300"
          >
            {open ? t('doctor.hideDismissed') : t('doctor.showDismissed')}
            <ChevronDown size={14} aria-hidden className={open ? 'rotate-180' : ''} />
          </button>
        )}
      </div>
      {open && (
        <div className="border-t border-[#f1f1f3] dark:border-ink-800">
          {ORDER.map((sev) => {
            const items = live.filter((f) => f.severity === sev);
            if (items.length === 0) return null;
            const { Icon, tone } = STYLE[sev];
            return (
              <div key={sev} role={sev === 'blocker' ? 'alert' : undefined}>
                <h4 className={`flex items-center gap-1.5 px-4 pt-3 text-[12.5px] font-semibold ${tone}`}>
                  <Icon size={14} aria-hidden />
                  {t(`doctor.groups.${sev}` as 'doctor.groups.blocker')}
                </h4>
                <ul className="divide-y divide-[#f1f1f3] dark:divide-ink-800">
                  {items.map((f) => (
                    <Finding
                      key={f.key}
                      f={f}
                      dataSourceId={dataSourceId}
                      reportTarget={report.target}
                      onFix={onFix}
                      isApplied={isApplied}
                      readOnly={readOnly}
                    />
                  ))}
                </ul>
              </div>
            );
          })}
          {blockers > 0 && (
            <p className="px-4 pb-1 pt-2 text-[12.5px] text-ink-500 dark:text-ink-400">{t('doctor.trainStays')}</p>
          )}
          {ignored.length > 0 && (
            <div className="border-t border-[#f1f1f3] px-4 py-2 dark:border-ink-800">
              <button
                type="button"
                aria-expanded={showDismissed}
                onClick={() => setShowDismissed((v) => !v)}
                className="text-[12.5px] font-medium text-accent-700 hover:underline dark:text-accent-300"
              >
                {t('doctor.dismissedCount', { count: ignored.length })} · {showDismissed ? t('doctor.hideDismissed') : t('doctor.showDismissed')}
              </button>
              {showDismissed && (
                <ul className="mt-1 divide-y divide-[#f1f1f3] dark:divide-ink-800">
                  {ignored.map((f) => (
                    <Finding
                      key={f.key}
                      f={f}
                      dataSourceId={dataSourceId}
                      reportTarget={report.target}
                      readOnly
                    />
                  ))}
                </ul>
              )}
            </div>
          )}
          {(report.sampled || report.truncated) && (
            <p className="border-t border-[#f1f1f3] px-4 py-2 text-[12px] text-ink-500 dark:border-ink-800 dark:text-ink-400">
              {report.sampled &&
                t('doctor.sampled', {
                  rows: formatInteger(report.rows_used),
                  total: formatInteger(report.rows),
                  columns: formatInteger(report.columns_used),
                  totalColumns: formatInteger(report.columns),
                })}{' '}
              {report.truncated && t('doctor.truncated')}
            </p>
          )}
        </div>
      )}
    </section>
  );
}

function Finding({
  f,
  dataSourceId,
  reportTarget,
  onFix,
  isApplied,
  readOnly,
}: {
  f: DoctorFinding;
  dataSourceId: string;
  reportTarget: string | null;
  onFix?: (fix: DoctorFix) => void;
  isApplied?: (fix: DoctorFix) => boolean;
  readOnly?: boolean;
}) {
  const { t } = useTranslation('data');
  const qc = useQueryClient();
  const [asking, setAsking] = useState(false);
  const [reason, setReason] = useState('');
  const refresh = () => qc.invalidateQueries({ queryKey: ['data-sources', dataSourceId, 'doctor'] });
  const dismiss = useMutation({
    mutationFn: () => doctorApi.dismiss(dataSourceId, f.key, reason.trim()),
    onSuccess: () => {
      setAsking(false);
      setReason('');
      void refresh();
    },
  });
  const restore = useMutation({
    mutationFn: () => doctorApi.restore(dataSourceId, f.key),
    onSuccess: () => void refresh(),
  });
  const help = HELP_FOR[f.code];
  const dim = !!f.dismissed;
  const all = isHandled(f, isApplied);
  return (
    <li className={`px-4 py-2.5 text-[13px] ${dim || all ? 'opacity-70' : ''}`}>
      <p className="flex flex-wrap items-start gap-x-1.5 text-ink-800 dark:text-ink-100">
        <span className="min-w-0 break-words">{findingText(f, reportTarget, t)}</span>
        {help && <HelpTip id={help} />}
      </p>
      {f.columns.length > 0 && (
        <p className="mt-1 flex flex-wrap gap-1">
          {f.columns.slice(0, 8).map((c) => (
            <code key={c} data-i18n-ignore className="rounded-[6px] bg-ink-100 px-1.5 py-0.5 font-mono text-[11.5px] dark:bg-ink-800">
              {c}
            </code>
          ))}
          {f.columns_total > 8 && (
            <span className="text-[11.5px] text-ink-500">{t('doctor.more', { count: f.columns_total - 8 })}</span>
          )}
        </p>
      )}
      {f.dismissed && (
        <p className="mt-1 text-[12.5px] text-ink-500 dark:text-ink-400">
          {t('doctor.dismissedBy', { reason: f.dismissed.reason })}
        </p>
      )}
      <div className="mt-1.5 flex flex-wrap items-center gap-2">
        {!f.dismissed &&
          f.fixes.map((fix, i) => {
            const applied = isApplied?.(fix) ?? false;
            if (!onFix) return null;
            return applied ? (
              <span
                key={i}
                className="inline-flex items-center gap-1 text-[12.5px] font-medium text-success-800 dark:text-success-300"
              >
                <Check size={14} aria-hidden />
                {fixLabel(fix, t)} · {t('doctor.fixes.applied')}
              </span>
            ) : (
              <Button key={i} className="!py-1 !text-[12.5px]" disabled={readOnly} onClick={() => onFix(fix)}>
                {fixLabel(fix, t)}
              </Button>
            );
          })}
        {!f.dismissed && f.fixes.length > 0 && !onFix && (
          <span className="text-[12px] text-ink-500 dark:text-ink-400">{t('doctor.fixes.dataPage')}</span>
        )}
        {!f.dismissed && !asking && (
          <button
            type="button"
            onClick={() => setAsking(true)}
            className="text-[12.5px] text-ink-500 underline-offset-2 hover:underline dark:text-ink-400"
          >
            {t('doctor.dismiss')}
          </button>
        )}
        {f.dismissed && (
          <Button icon={Undo2} className="!py-1 !text-[12.5px]" disabled={restore.isPending} onClick={() => restore.mutate()}>
            {t('doctor.restore')}
          </Button>
        )}
      </div>
      {asking && (
        <form
          className="mt-2 flex flex-wrap items-center gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (reason.trim().length >= 3) dismiss.mutate();
          }}
        >
          <label className="sr-only" htmlFor={`why-${f.key}`}>
            {t('doctor.dismissTitle')}
          </label>
          <input
            id={`why-${f.key}`}
            className="input min-w-[12rem] flex-1 !py-1 text-[13px]"
            value={reason}
            maxLength={300}
            placeholder={t('doctor.dismissPlaceholder')}
            onChange={(e) => setReason(e.target.value)}
          />
          <Button type="submit" variant="primary" className="!py-1 !text-[12.5px]" disabled={reason.trim().length < 3 || dismiss.isPending}>
            {t('doctor.dismissSave')}
          </Button>
          <Button className="!py-1 !text-[12.5px]" onClick={() => setAsking(false)}>
            {t('doctor.dismissCancel')}
          </Button>
        </form>
      )}
      {(dismiss.error || restore.error) && (
        <p role="alert" className="error mt-1 !text-[12.5px]">
          {errorMessage(dismiss.error ?? restore.error)}
        </p>
      )}
    </li>
  );
}
