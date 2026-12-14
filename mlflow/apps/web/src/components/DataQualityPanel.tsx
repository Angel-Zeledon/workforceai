/**
 * Deterministic data-quality signals for the Data step.
 *
 * Renders what `GET /data-sources/:id/profile` computes server-side
 * (services/api/pycaret_server/api/profile_signals.py): the 0-100 quality
 * score with its weighted component breakdown, the suggested task with its
 * reason, leakage / duplicate-column / class-balance findings with the
 * statistic that triggered each, and a note when leakage scoring ran on a
 * sample or a capped feature set. Nothing here is computed client-side.
 */

import { AlertTriangle, Copy, Info, Lightbulb, Scale, ShieldAlert } from 'lucide-react';
import type { ReactNode } from 'react';
import { Trans, useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import type {
  DatasetClassBalance,
  DatasetLeakage,
  DatasetProfile,
  DatasetQuality,
  DatasetSuggestedTask,
} from '@/api/endpoints';
import { Card } from '@/components/ui/Card';
import { WithHelp } from '@/components/ui/HelpTip';

import {
  leakageMeasureText,
  qualityDetailText,
  suggestionReasonText,
  taskLabelKey,
  warningKindLabel,
  warningText,
} from './dataQuality.helpers';
import { formatDecimal, formatFixed, formatInteger, formatNumber, formatPercent } from '@/i18n/format';

const COMPONENT_LABEL = {
  missing: 'quality.components.missing',
  leakage: 'quality.components.leakage',
  duplicate_rows: 'quality.components.duplicateRows',
  duplicate_columns: 'quality.components.duplicateColumns',
  uninformative_columns: 'quality.components.uninformativeColumns',
  outliers: 'quality.components.outliers',
  high_correlation: 'quality.components.highCorrelation',
  class_balance: 'quality.components.classBalance',
} as const;

type ComponentLabelKey = (typeof COMPONENT_LABEL)[keyof typeof COMPONENT_LABEL];

function componentLabel(name: string, t: TFunction<'data'>): string {
  const key = (COMPONENT_LABEL as Record<string, ComponentLabelKey | undefined>)[name];
  return key ? t(key) : name;
}

const SEVERITY_LABEL = {
  warn: 'quality.severity.warn',
  error: 'quality.severity.error',
  info: 'quality.severity.info',
} as const;

type SeverityLabelKey = (typeof SEVERITY_LABEL)[keyof typeof SEVERITY_LABEL];


function scoreTone(score: number): string {
  if (score >= 80) return 'text-emerald-600 dark:text-emerald-400';
  if (score >= 60) return 'text-amber-600 dark:text-amber-400';
  return 'text-red-600 dark:text-red-400';
}

function penaltyBar(penalty: number): string {
  if (penalty <= 0.05) return 'bg-emerald-500';
  if (penalty < 0.5) return 'bg-amber-500';
  return 'bg-red-500';
}

// ─── Quality score ──────────────────────────────────────────

export function QualityScoreCard({ quality }: { quality: DatasetQuality }) {
  const { t } = useTranslation('data');
  return (
    <Card header={<WithHelp id="data.qualityScore">{t('quality.scoreTitle')}</WithHelp>}>
      <div className="flex flex-col gap-5 sm:flex-row sm:items-start">
        <div className="shrink-0">
          <div className="flex items-baseline gap-2">
            <span
              data-testid="quality-score"
              className={`text-5xl font-semibold tabular-nums tracking-tight ${scoreTone(quality.score)}`}
            >
              {formatInteger(quality.score)}
            </span>
            <span className="text-sm text-ink-500">/ 100</span>
          </div>
          <div className="mt-1 text-xs text-ink-500">
            {t('quality.grade')}{' '}
            <span className="font-semibold text-ink-800 dark:text-ink-100" data-i18n-ignore>
              {quality.grade}
            </span>
          </div>
        </div>
        <ul className="min-w-0 flex-1 space-y-2.5" aria-label={t('quality.componentsAria')}>
          {quality.components.map((c) => (
            <li key={c.name}>
              <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5 text-xs">
                <span className="font-medium text-ink-800 dark:text-ink-100">
                  {componentLabel(c.name, t)}
                </span>
                <span className="text-right font-mono tabular-nums text-ink-500">
                  {t('quality.penaltyWeight', {
                    penalty: formatPercent(c.penalty, 0),
                    weight: formatDecimal(c.weight, 2),
                  })}
                </span>
              </div>
              <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-ink-100 dark:bg-ink-800">
                <div
                  className={`h-full rounded-full ${penaltyBar(c.penalty)}`}
                  style={{ width: `${Math.max(c.penalty > 0 ? 2 : 0, c.penalty * 100)}%` }}
                />
              </div>
              <p className="mt-1 text-[11px] text-ink-500">{qualityDetailText(c, t)}</p>
            </li>
          ))}
        </ul>
      </div>
      <p className="mt-4 flex items-start gap-2 text-[11px] text-ink-500">
        <Info className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />
        <span>{t('quality.explanation')}</span>
      </p>
    </Card>
  );
}

// ─── Suggested task ─────────────────────────────────────────

export function SuggestedTaskCard({ suggestion }: { suggestion: DatasetSuggestedTask }) {
  const { t } = useTranslation('data');
  const taskKey = suggestion.task ? taskLabelKey(suggestion.task) : null;
  return (
    <Card
      header={
        <>
          <Lightbulb className="h-4 w-4 text-accent-600" aria-hidden />
          <WithHelp id="data.suggestedTask">{t('quality.suggestedTaskTitle')}</WithHelp>
        </>
      }
    >
      <div data-testid="suggested-task">
        {suggestion.task ? (
          <div className="text-base font-semibold text-ink-900 dark:text-ink-50">
            {taskKey ? t(taskKey) : suggestion.task}
          </div>
        ) : (
          <div className="text-base font-semibold text-amber-700 dark:text-amber-400">
            {t('quality.noTaskSuggested')}
          </div>
        )}
        <p className="mt-1 text-sm text-ink-600 dark:text-ink-300">
          {suggestionReasonText(suggestion, t)}
        </p>
        <p className="mt-2 text-[11px] text-ink-500">
          {t('quality.suggestedTaskHint')}
        </p>
      </div>
    </Card>
  );
}

// ─── Findings: leakage, duplicates, balance ─────────────────

const SEV_PILL: Record<string, string> = {
  warn: 'bg-amber-50 text-amber-700 dark:bg-amber-500/15 dark:text-amber-300',
  error: 'bg-red-50 text-red-700 dark:bg-red-500/15 dark:text-red-300',
  info: 'bg-blue-50 text-blue-700 dark:bg-blue-500/15 dark:text-blue-300',
};

function Finding({
  severity,
  title,
  children,
}: {
  severity: string;
  title: string;
  children: ReactNode;
}) {
  const { t } = useTranslation('data');
  const sevKey = (SEVERITY_LABEL as Record<string, SeverityLabelKey | undefined>)[severity];
  return (
    <li className="px-3.5 py-3">
      <div className="flex items-center gap-2">
        <span
          className={`rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase ${SEV_PILL[severity] ?? SEV_PILL.info}`}
        >
          {sevKey ? t(sevKey) : severity}
        </span>
        <span className="font-mono text-xs text-ink-700 dark:text-ink-200">{title}</span>
      </div>
      <div className="mt-1.5 text-sm text-ink-700 dark:text-ink-200">{children}</div>
    </li>
  );
}

function LeakageSection({
  leakage,
  warnings,
}: {
  leakage: DatasetLeakage;
  warnings: DatasetProfile['warnings'];
}) {
  const { t } = useTranslation('data');
  const flagged = warnings.filter((w) => w.kind === 'possible_leakage');
  const sampling = leakage.sampling;
  const top = leakage.scores.slice(0, 5);
  return (
    <Card
      header={
        <>
          <ShieldAlert className="h-4 w-4 text-ink-500" aria-hidden />
          <WithHelp id="terms.leakage">{t('quality.leakageTitle')}</WithHelp>
        </>
      }
    >
      {flagged.length === 0 ? (
        <p className="text-sm text-ink-600 dark:text-ink-300">
          {leakage.target
            ? t('quality.leakageNoneNamed', {
                target: leakage.target,
                threshold: formatFixed(leakage.suspicious_threshold, 2),
              })
            : t('quality.leakageNone', { threshold: formatFixed(leakage.suspicious_threshold, 2) })}
        </p>
      ) : (
        <ul
          className="-mx-3.5 -my-3 divide-y divide-[#f1f1f3] dark:divide-ink-800"
          data-testid="leakage-findings"
        >
          {flagged.map((w) => {
            const score = leakage.scores.find((s) => s.column === w.column);
            return (
              <Finding key={w.column ?? w.message} severity={w.severity} title={w.column ?? ''}>
                {score && (
                  <div className="mb-1 font-mono text-xs text-ink-500">
                    {t('quality.strength', { value: formatFixed(score.strength, 2) })} ·{' '}
                    <span>{leakageMeasureText(score, t)}</span>
                  </div>
                )}
                <span>{warningText(w, t)}</span>
              </Finding>
            );
          })}
        </ul>
      )}
      {top.length > 0 && (
        <div className="mt-4">
          <div className="mb-1.5 text-[11px] font-medium uppercase tracking-wide text-ink-500">
            {t('quality.strongest')}
          </div>
          <ul className="space-y-1">
            {top.map((s) => (
              <li key={s.column} className="flex items-center gap-2 text-xs">
                <span
                  className="w-32 shrink-0 truncate font-mono text-ink-700 dark:text-ink-200"
                  title={s.column}
                >
                  {s.column}
                </span>
                <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-ink-100 dark:bg-ink-800">
                  <div
                    className={`h-full rounded-full ${s.strength >= leakage.suspicious_threshold ? 'bg-red-500' : 'bg-accent-500'}`}
                    style={{ width: `${Math.max(2, s.strength * 100)}%` }}
                  />
                </div>
                <span className="w-10 text-right font-mono tabular-nums text-ink-500">
                  {formatFixed(s.strength, 2)}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {sampling && (sampling.sampled || sampling.capped) && (
        <p
          data-testid="leakage-sampling"
          className="mt-3 flex items-start gap-2 rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-800 dark:bg-amber-500/10 dark:text-amber-200"
        >
          <Info className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />
          <span>
            {t('quality.subset', {
              parts: [
                sampling.sampled &&
                  t('quality.subsetRows', {
                    used: formatInteger(sampling.rows_used),
                    total: formatInteger(sampling.rows_total),
                  }),
                sampling.capped &&
                  t('quality.subsetColumns', {
                    scored: formatInteger(sampling.features_scored),
                    eligible: formatInteger(sampling.features_eligible),
                    cap: formatInteger(sampling.feature_cap),
                  }),
              ]
                .filter(Boolean)
                .join('; '),
            })}
          </span>
        </p>
      )}
    </Card>
  );
}

function DuplicateColumnsSection({ groups }: { groups: string[][] }) {
  const { t } = useTranslation('data');
  return (
    <Card
      header={
        <>
          <Copy className="h-4 w-4 text-ink-500" aria-hidden />
          <WithHelp id="terms.duplicateRows">{t('quality.duplicateTitle')}</WithHelp>
        </>
      }
    >
      <ul className="space-y-2" data-testid="duplicate-columns">
        {groups.map((g) => (
          <li key={g.join('|')} className="text-sm text-ink-700 dark:text-ink-200">
            <Trans
              t={t}
              i18nKey="quality.duplicateBody"
              values={{ columns: g.join(', '), drop: formatInteger(g.length - 1) }}
              components={{ cols: <span className="font-mono text-xs" data-i18n-ignore /> }}
            />
          </li>
        ))}
      </ul>
    </Card>
  );
}

function ClassBalanceSection({
  balance,
  warnings,
}: {
  balance: DatasetClassBalance;
  warnings: DatasetProfile['warnings'];
}) {
  const { t } = useTranslation('data');
  const related = warnings.filter((w) => w.kind === 'class_imbalance' || w.kind === 'rare_class');
  const shown = balance.classes.slice(0, 8);
  return (
    <Card
      header={
        <>
          <Scale className="h-4 w-4 text-ink-500" aria-hidden />
          <WithHelp id="terms.classBalance">{t('quality.balanceTitle')}</WithHelp>
          <span className="ml-auto font-mono text-xs font-normal text-ink-500">
            {t('quality.balanceRatio', { ratio: formatFixed(balance.imbalance_ratio, 1) })}
          </span>
        </>
      }
    >
      <ul className="space-y-1.5" data-testid="class-balance">
        {shown.map((c) => (
          <li key={c.value} className="flex items-center gap-2 text-xs">
            <span
              className="w-28 shrink-0 truncate font-mono text-ink-700 dark:text-ink-200"
              title={c.value}
              data-i18n-ignore
            >
              {c.value}
            </span>
            <div className="h-2 flex-1 overflow-hidden rounded-full bg-ink-100 dark:bg-ink-800">
              <div
                className="h-full rounded-full bg-accent-500"
                style={{ width: `${Math.max(2, c.pct * 100)}%` }}
              />
            </div>
            <span className="w-24 text-right font-mono tabular-nums text-ink-500">
              {formatInteger(c.count)} ·{' '}
              {formatNumber(c.pct, { style: 'percent', minimumFractionDigits: 1, maximumFractionDigits: 1 })}
            </span>
          </li>
        ))}
      </ul>
      {balance.classes.length > shown.length && (
        <p className="mt-1.5 text-[11px] text-ink-500">
          {t('quality.moreClasses', {
            count: balance.classes.length - shown.length,
            n: formatInteger(balance.classes.length - shown.length),
          })}
        </p>
      )}
      {related.length > 0 && (
        <ul className="-mx-3.5 mt-3 divide-y divide-[#f1f1f3] border-t border-[#f1f1f3] dark:divide-ink-800 dark:border-ink-800">
          {related.map((w) => (
            <Finding key={w.kind} severity={w.severity} title={warningKindLabel(w.kind, t)}>
              <span>{warningText(w, t)}</span>
            </Finding>
          ))}
        </ul>
      )}
    </Card>
  );
}

// ─── Composite ──────────────────────────────────────────────

export function DataQualityPanel({ profile }: { profile: DatasetProfile }) {
  const { quality, suggested_task: suggestion, leakage, class_balance: balance } = profile;
  const dupGroups = profile.duplicate_columns ?? [];
  const hasTarget = !!profile.target;
  const { t } = useTranslation('data');
  return (
    <div className="space-y-4">
      {!hasTarget && (
        <p className="flex items-start gap-2 rounded-lg border border-[#ececef] bg-white px-3 py-2 text-xs text-ink-600 dark:border-ink-800 dark:bg-ink-900 dark:text-ink-300">
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-ink-500 dark:text-ink-400" aria-hidden />
          <span>{t('quality.noTarget')}</span>
        </p>
      )}
      <div className="grid gap-4 lg:grid-cols-3">
        <div className="lg:col-span-2">{quality && <QualityScoreCard quality={quality} />}</div>
        <div>{suggestion && <SuggestedTaskCard suggestion={suggestion} />}</div>
      </div>
      {leakage && hasTarget && <LeakageSection leakage={leakage} warnings={profile.warnings} />}
      {dupGroups.length > 0 && <DuplicateColumnsSection groups={dupGroups} />}
      {balance && <ClassBalanceSection balance={balance} warnings={profile.warnings} />}
    </div>
  );
}
